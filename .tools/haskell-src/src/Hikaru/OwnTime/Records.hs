{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE ScopedTypeVariables #-}
module Hikaru.OwnTime.Records
  ( validPieceId, CompletionKind(..), completionText, completionOf, PieceStatus(..), pieceStatusOf, pieceStatusText,
    pieceStatusWord, LandingFile(..), WorkDraft(..), landingOf, ExitSeen(..), readLanding, exitObservation, keepFootprint,
    keepStructured, numberDrafts, retryFootprints, unreadableFootprintMarks, historyDay,
    historyShown, historyOutcome, historySegmentEnd, recordCompletion
  ) where

import Control.Exception (IOException, try)
import Control.Monad (forM, forM_, unless, when)
import Crypto.Hash (Digest, SHA256, hash)
import qualified Data.Aeson as A
import qualified Data.Aeson.Key as K
import qualified Data.Aeson.KeyMap as KM
import qualified Data.ByteString as B
import qualified Data.ByteString.Char8 as BC
import qualified Data.ByteString.Lazy as BL
import Data.List (sort)
import Data.Maybe (fromMaybe, isJust)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time
import Data.Time.Format.ISO8601 (iso8601ParseM, iso8601Show)
import Hikaru.Config (Config(dataRoot))
import Hikaru.HouseDay (houseDayDate, houseDayFromJST)
import Hikaru.OwnTime.Engine hiding (Done, step)
import Hikaru.OwnTime.Errors (invalidFile)
import Hikaru.OwnTime.Recovery (readDone, DoneFile(..))
import Hikaru.OwnTime.Health (writeGood)
import Hikaru.OwnTime.Fatigue hiding (Interrupted)
import Hikaru.OwnTime.Michikusa
import Hikaru.OwnTime.Runtime
import Hikaru.OwnTime.Store hiding (count)
import Hikaru.OwnTime.Trigger hiding (Dropped)
import Hikaru.OwnTime.Unit
import qualified Hikaru.Store.Coordinator as Store
import System.Directory (createDirectoryIfMissing, listDirectory, removeFile)
import System.Environment (getExecutablePath)
import System.FilePath ((</>), takeDirectory)
import System.IO (hPutStrLn, stderr)
import System.IO.Error (catchIOError, isDoesNotExistError)

validPieceId :: T.Text -> Bool
validPieceId t = not (T.null t) && T.length t <= 40 && not ("/" `T.isInfixOf` t) && not ("." `T.isPrefixOf` t) && not ("\\" `T.isInfixOf` t)

data LandingFile = LandingFile
  { lfLanding  :: Landing
  , lfItems    :: [ReportItem]       -- ^ materials（なければ material_id ほかの欄から一つ）
  , lfStep     :: Maybe Step
  , lfRechoice :: Maybe Rechoice
  , lfDropped  :: Int                -- ^ materials の中で読めなかった（material_id がない、形が違う）ので外した数
  , lfSelfReport :: Maybe Unit       -- ^ self_report（その日はじめのコマの、きょうの調子）
  , lfWorks    :: [WorkItem]         -- ^ works（書いた・作った。思ひ草の一篇ごと）
  , lfWorkRaw  :: [WorkDraft]         -- ^ works の元の形（稿のファイル、改め、覚え書きなどを、思ひ草にしまうため）
  , lfReview   :: Maybe String       -- ^ 数に入れずに置いて、見てもらうわけ（読めない項目、読むのと書くのが一コマに混ざった）
  , lfReported :: [(MaterialId, Double)] -- ^ 書いた・作ったの、報告どおりの分（核定の前。突き合わせのため）
  }

data WorkDraft = WorkDraft
  { wdId :: Maybe MaterialId
  , wdFile :: Maybe (Either String T.Text)  -- ^ 書かれていない・null・空なら Nothing（稿は変えていない）。書いてあるのに文字でなければ Left
  , wdChange :: Maybe T.Text
  , wdKind :: Maybe T.Text
  , wdTitle :: Maybe T.Text
  , wdOrigin :: Maybe T.Text
  , wdStatus :: Maybe PieceStatus
  , wdMemo :: Maybe T.Text
  , wdHowToRun :: Maybe T.Text
  , wdRan :: Maybe Bool
  , wdRunNote :: Maybe T.Text
  }

workDraftOf :: A.Object -> WorkDraft
workDraftOf o = WorkDraft (MaterialId <$> textField "piece_id" o) (draftField (KM.lookup "draft" o))
  (textField "change" o) (textField "kind" o) (textField "title" o) (textField "origin" o)
  (pieceStatusOf <$> textField "status" o) (textField "memo" o) (textField "how_to_run" o)
  (case KM.lookup "ran" o of { Just (A.Bool b) -> Just b; _ -> Nothing }) (textField "run_note" o)

data ExitSeen = ExitConfirmed | ExitUnconfirmed

draftField :: Maybe A.Value -> Maybe (Either String T.Text)
draftField value = case value of
  Nothing -> Nothing
  Just A.Null -> Nothing
  Just (A.String t) | T.null (T.strip t) -> Nothing
                    | otherwise -> Just (Right t)
  Just _ -> Just (Left "draft 不是文字")

readLanding :: ExitSeen -> UTCTime -> FilePath -> IO (Maybe LandingFile)
readLanding seen now rdir = do
  l <- loadObject (rdir </> "landing.json")
  case l of
    Got o -> pure (Just (landingOf now o))
    Absent -> pure Nothing
    Bad why | ExitConfirmed <- seen -> pure (Just (landingOf now KM.empty) { lfReview = Just ("landing.json が読めない（" ++ why ++ "）") })
    Bad why -> invalidFile (rdir </> "landing.json") why

landingOf :: UTCTime -> A.Object -> LandingFile
landingOf now o = parsed
  where
    numberOr k fields = case KM.lookup k fields of { Just (A.Number n) -> Just (realToFrac n :: Double); _ -> Nothing }
    textOr k fields = case KM.lookup k fields of { Just (A.String t) | not (T.null t) -> Just t; _ -> Nothing }
    unitOr k fields = numberOr k fields >>= unit
    parsed =
      let delivered = case KM.lookup "delivered" o of { Just (A.Bool b) -> b; _ -> False }
          step = case textOr "willing" o of
            Just "continue" -> Just (Stay Continue)
            Just "revisit" -> Just (Stay Revisit)
            Just "unsure" -> Just (Stay Unsure)
            Just "enough" -> Just (Leave Enough)
            Just "rest" -> Just (Leave RestFirst)
            _ -> Nothing
          enough = case KM.lookup "enough" o of { Just (A.Bool b) -> b; _ -> False } || step == Just (Leave Enough)
          nextMin = case numberOr "next_earliest_minutes" o of
            Just n | n > 0 -> Just n
            _ -> if step == Just (Leave RestFirst) then Just (pRRestHalf defaultParams) else Nothing
          next = fmap (\n -> addUTCTime (realToFrac (n * 60)) now) nextMin
          validMinutes x = case numberOr "minutes" x of
            Just n | n >= 0, not (isNaN n), not (isInfinite n) -> Just n
            _ -> Nothing
          itemOf x = case (textOr "material_id" x, validMinutes x) of
            (Just mat, Just mins) -> Just (ReportItem (MaterialId mat) (fromMaybe UnknownOrigin (textOr "origin" x >>= originOf)) (unitOr "interest" x) (unitOr "burden" x) mins)
            _ -> Nothing
          (items, dropped) = case KM.lookup "materials" o of
            Just (A.Array xs) ->
              let raw = foldr (:) [] xs
                  ok = [ it | A.Object x <- raw, Just it <- [itemOf x] ]
              in (ok, length raw - length ok)
            _ -> case (textOr "material_id" o, itemOf o) of
                   (Nothing, _) -> ([], 0)
                   (Just _, Just it) -> ([it], 0)
                   (Just _, Nothing) -> ([], 1)
          rechoice = case textOr "rechoice" o of
            Just "keep" -> Just KeepGoing
            Just "let_go" -> Just LetGo
            _ -> Nothing
          (workRaw, workAll) = case KM.lookup "works" o of
            Just (A.Array xs) -> let all' = foldr (:) [] xs in ([ x | A.Object x <- all' ], length all')
            Nothing -> ([], 0)
            Just A.Null -> ([], 0)
            Just _ -> ([], 1)
          workOf x = case (textOr "piece_id" x, validMinutes x) of
            (Just pid, Just mins) | validPieceId pid ->
              Just (WorkItem (MaterialId pid) (fromMaybe MyOwn (textOr "origin" x >>= originOf)) (unitOr "interest" x) (unitOr "burden" x) mins)
            _ -> Nothing
          works = [ w | Just w <- map workOf workRaw ]
          droppedW = workAll - length works
      in LandingFile (Landing (delivered || not (null works)) enough next False) items step rechoice (dropped + droppedW) (unitOr "self_report" o) works (map workDraftOf workRaw) Nothing [ (wiMaterial w, wiMinutes w) | w <- works ]

exitObservation :: RunEnv -> UTCTime -> ExitSeen -> Run -> IO (Observation, Maybe LandingFile)
exitObservation env now seen r = do
  let rdir = runDirOf (reWork env) r
  lf <- readLanding seen now rdir
  let held l why = pure (Arrived (runId r) (Landing False False Nothing True), Just l { lfItems = [], lfWorks = [], lfReview = Just why })
  case lf of
    Just l | Just why <- lfReview l -> held l why
    Just l | lfDropped l > 0 -> held l ("materials／works に読めない項目が " ++ show (lfDropped l) ++ " つ")
    Just l | any ((> 0) . riMinutes) (lfItems l) && any ((> 0) . wiMinutes) (lfWorks l) -> held l "一コマに、読むのと書く・作るが混ざっている"
    Just l -> do
      let wall = max 0 (realToFrac (diffUTCTime now (runStartedAt r)) / 60) :: Double
          capWorks _ [] = []
          capWorks left (w : ws) = let d = min left (max 0 (wiMinutes w)) in w { wiMinutes = d } : capWorks (left - d) ws
          l' = l { lfWorks = capWorks wall (lfWorks l) }
      pure (Arrived (runId r) ((lfLanding l') { landDelivered = any ((> 0) . riMinutes) (lfItems l') || any ((> 0) . wiMinutes) (lfWorks l') }), Just l')
    Nothing -> do
      let resultPath = rdir </> "result.json"
      loaded <- loadObject resultPath
      result <- case loaded of
        Bad why | ExitConfirmed <- seen -> do
          raw <- B.readFile resultPath
          unless (BC.all (`elem` (" \t\r\n" :: String)) raw) $
            runLog (reDir env) now (resultPath ++ " 读不了（" ++ why ++ "）。子进程已经退出，按没有结果收尾，文件原样留着")
          pure Absent
        _ -> pure loaded
      th <- throttledUntil now resultPath result
      pure $ case th of
        Just resumeAt -> (Throttled resumeAt, Nothing)
        Nothing -> (Vanished, Nothing)

throttledUntil :: UTCTime -> FilePath -> Load A.Object -> IO (Maybe (Maybe UTCTime))
throttledUntil now path l =
  case l of
    Bad why -> invalidFile path why
    Got o | Just (A.Number 429) <- KM.lookup "api_error_status" o -> pure (Just (resetAt (fromMaybe "" (textField "result" o))))
    _ -> pure Nothing  -- 429 のほかは、文に limit とあっても窓の上限とは見ない（max turns なども失敗として数える。Codex の審査 A6）
  where
    -- 「resets 7:50am」「resets 11pm」
    resetAt t =
      let ws = T.words (T.toLower t)
          after = drop 1 (dropWhile (/= "resets") ws)
      in case after of
           (w : _) | Just (h, m) <- clock (T.unpack (T.filter (`notElem` (",.()" :: String)) w)) ->
             let local = utcToLocalTime jstZone now
                 today = localDay local
                 cand = localTimeToUTC jstZone (LocalTime today (TimeOfDay h m 0))
             in Just (if cand <= now then addUTCTime 86400 cand else cand)
           _ -> Nothing
    clock w =
      let (num, ap) = span (`elem` ("0123456789:" :: String)) w
          (hs, ms) = break (== ':') num
          h0 = readInt hs
          m0 = case ms of { ':' : rest -> readInt rest; _ -> Just 0 }
      in case (h0, m0) of
           (Just h, Just m) | h >= 0, h <= 12, m >= 0, m < 60 ->
             let h' = case ap of { "pm" | h < 12 -> h + 12; "am" | h == 12 -> 0; _ -> h } in Just (h', m)
           _ -> Nothing
    readInt xs = if not (null xs) && all (`elem` ("0123456789" :: String)) xs then Just (read xs) else Nothing


removePending :: FilePath -> IO ()
removePending path = removeFile path `catchIOError` \err ->
  if isDoesNotExistError err then pure () else ioError err

keepFootprint :: RunEnv -> UTCTime -> Run -> IO ()
keepFootprint env now r = do
  let rdir = runDirOf (reWork env) r
      fp = rdir </> "footprint.md"
      pendingMark = rdir </> "footprint.pending"
      absentMark = rdir </> "footprint.absent"
      finishAbsent = do
        finished <- filePresent absentMark
        unless finished $ do
          writeAtomic absentMark "absent\n"
          runLog (reDir env) now "运行已结束且没有足迹正文，不再重试"
        removePending pendingMark
  -- This function is called only for a finished run. An active run's old
  -- pending marker is explicitly excluded by retryFootprints.
  body <- missingAsNothing (B.readFile fp)
  case body of
   Nothing -> finishAbsent
   Just text -> do
    if B.null (BC.strip text) then finishAbsent else do
      pending <- filePresent pendingMark
      unless pending $ writeAtomic pendingMark (BL.fromStrict (TE.encodeUtf8 (T.pack (show (runSlot r) ++ " " ++ iso8601Show (runStartedAt r) ++ "\n"))))
      hd <- houseDayOf (runStartedAt r)
      let day = houseDayDate hd
          dirM = dataRoot (reConfig env) </> ".みちくさ"
          path = dirM </> (formatTime defaultTimeLocale "%Y-%m-%d" day ++ ".md.b64")
          RunId rid = runId r
          marker = TE.encodeUtf8 (T.pack ("<!-- run " ++ show rid ++ " -->"))
          heading = TE.encodeUtf8 (T.pack ("\n## " ++ clockJST (runStartedAt r) ++ "（第 " ++ show (runSlot r) ++ " コマ）\n")) <> marker <> "\n\n"
          fresh = TE.encodeUtf8 (T.pack ("# みちくさ　" ++ formatTime defaultTimeLocale "%Y年%-m月%-d日" day ++ "\n"))
      let broken = runLog (reDir env) now ("みちくさ " ++ path ++ " 解不开，这一格的足迹留在 " ++ fp ++ "，之后每分钟再试")
      withRecordBytes env path fresh broken $ \store plain ->
        if marker `B.isInfixOf` plain then do
          removePending pendingMark
          runLog (reDir env) now "这一格的足迹已经在みちくさ里了，不再写"
        else do
          Store.backup store path
          writeSealed path (plain <> heading <> text <> "\n")
          removePending pendingMark
          runLog (reDir env) now "足迹写进了みちくさ"

keepStructured :: RunEnv -> UTCTime -> Run -> LandingFile -> [(MaterialId, Int)] -> IO ()
keepStructured env now r lf drafts = do
  let rdir = runDirOf (reWork env) r
      RunId rid = runId r
      wherePlace = case skKind (runSeg r) of
        MarkedSession (Out w) -> Away w
        _ -> AtHome
      tags = Tags (runStartedAt r) wherePlace (segKeyText (runSeg r)) rid
                  ([ (riMaterial it, riOrigin it, riMinutes it) | it <- lfItems lf ] ++ [ (wiMaterial w, wiOrigin w, wiMinutes w) | w <- lfWorks lf ])
                  drafts
  l <- loadObject (rdir </> "landing.json")
  case l of
    Got o -> do
      let (fps, bad) = parseFootprints tags o
      forM_ bad $ \e -> runLog (reDir env) now ("五栏 " ++ e ++ "：读不进类型，留在 landing.json，等人看")
      unless (null fps) $ do
        hd <- houseDayOf (runStartedAt r)
        let dirM = dataRoot (reConfig env) </> ".みちくさ"
            path = dirM </> (formatTime defaultTimeLocale "%Y-%m-%d" (houseDayDate hd) ++ ".footprints.jsonl.b64")
            stepMark = TE.encodeUtf8 (T.pack ("\"step\":\"run-" ++ show rid ++ "-"))
            body = B.concat [ BL.toStrict (A.encode (footprintValue f)) <> "\n" | f <- fps ]
        let broken = runLog (reDir env) now ("五栏的档 " ++ path ++ " 解不开，这一格的五栏没存（landing.json 里还在）")
        withRecordBytes env path "" broken $ \store plain ->
          unless (stepMark `B.isInfixOf` plain) $ do
            Store.backup store path
            writeSealed path (plain <> body)
            runLog (reDir env) now ("五栏存了 " ++ show (length fps) ++ " 行")
    Absent -> pure ()
    Bad why -> invalidFile (rdir </> "landing.json") why

numberDrafts :: RunEnv -> UTCTime -> Run -> [(MaterialId, Int)] -> IO ()
numberDrafts env now r kept = do
  hd <- houseDayOf (runStartedAt r)
  let RunId rid = runId r
      path = dataRoot (reConfig env) </> ".みちくさ" </> (formatTime defaultTimeLocale "%Y-%m-%d" (houseDayDate hd) ++ ".footprints.jsonl.b64")
      mine = T.pack ("run-" ++ show rid ++ "-")
      fix line = case A.decodeStrict line of
        Just (A.Object o)
          | Just step <- textField "step" o, mine `T.isPrefixOf` step
          , Just m <- textField "material" o, Just n <- lookup (MaterialId m) kept, n > 0
          , Just (A.Object visit) <- KM.lookup "visit" o, textField "opened" visit == Just "worked"
          , KM.lookup "draft" visit == Just (A.Number 0) ->
              BL.toStrict (A.encode (A.Object (KM.insert "visit" (A.Object (KM.insert "draft" (A.toJSON n) visit)) o)))
        _ -> line
  there <- filePresent path
  when there $ withRecordBytes env path "" (runLog (reDir env) now ("五栏的档 " ++ path ++ " 解不开，补存的稿号没有改")) $ \store plain -> do
    let fixed = BC.intercalate "\n" (map fix (BC.split '\n' plain))
    unless (fixed == plain) $ do
      Store.backup store path
      writeSealed path fixed
      runLog (reDir env) now "五栏里补存的篇，稿号改好了"

retryFootprints :: RunEnv -> UTCTime -> Maybe RunId -> IO ()
retryFootprints env now activeRun = do
  marks <- footprintMarks env
  forM_ [ r | (rid, Just r) <- marks, Just rid /= activeRun ] (keepFootprint env now)

unreadableFootprintMarks :: RunEnv -> IO [Int]
unreadableFootprintMarks env = do
  marks <- footprintMarks env
  pure [ n | (RunId n, Nothing) <- marks ]

footprintMarks :: RunEnv -> IO [(RunId, Maybe Run)]
footprintMarks env = do
  names <- maybe [] id <$> missingAsNothing (listDirectory (reWork env </> "runs"))
  fmap concat $ forM (sort [ read n :: Int | n <- names, not (null n), all (`elem` ['0' .. '9']) n ]) $ \n -> do
    body <- missingAsNothing (B.readFile (reWork env </> "runs" </> show n </> "footprint.pending"))
    pure [ (RunId n, markOf n (BC.unpack raw)) | Just raw <- [body] ]
  where
    markOf n raw = case words raw of
      [slot, at] | all (`elem` ['0' .. '9']) slot, Just t <- iso8601ParseM at -> Just (Run (RunId n) (SegKey t OutingSession) (read slot) t)
      _ -> Nothing


--
--


selfVersion :: IO String
selfVersion = do
  path <- getExecutablePath
  bytes <- B.readFile path
  pure (take 16 (show (hash bytes :: Digest SHA256)))

appendHistory :: RunEnv -> UTCTime -> FilePath -> [(K.Key, A.Value)] -> IO ()
appendHistory env now file fields = do
  version <- try selfVersion
  case version of
    Left (e :: IOException) -> warn "cannot read executable version for learning history" e
    Right v -> do
      saved <- try $ do
        createDirectoryIfMissing True dir
        B.appendFile path (BL.toStrict (A.encode (A.object (fields ++ ["version" A..= v, "written" A..= iso8601Show now]))) <> "\n")
      case saved of
        Left (e :: IOException) -> warn "cannot append learning history" e
        Right () -> pure ()
  where
    dir = takeDirectory (reDir env) </> "history"
    path = dir </> file
    warn operation e = do
      let detail = "RuntimeError: " ++ operation ++ ": " ++ show e
      hPutStrLn stderr detail
      -- The diagnostic is already visible even if the warning log is unwritable.
      runLog (reDir env) now detail `catchIOError` \logError ->
        hPutStrLn stderr ("RuntimeError: cannot write learning history warning: " ++ show logError)

historyDay :: RunEnv -> UTCTime -> UTCTime -> FatigueSnapshot -> FatigueSnapshot -> IO ()
historyDay env now dayStartT before after =
  let day = maybe "?" (formatTime defaultTimeLocale "%Y-%m-%d" . houseDayDate) (houseDayFromJST (utcToLocalTime jstZone dayStartT))
      frozen = snapDayFrozen before
  in appendHistory env now "days.jsonl"
       [ "kind" A..= ("day" :: T.Text), "day" A..= (day :: String)
       , "invested" A..= isJust frozen
       , "night_quiet_min" A..= snapWindowUsed before
       , "U_m" A..= fmap (\(u, _, _) -> u) frozen, "B_day" A..= fmap (\(_, b, _) -> b) frozen
       , "D_start" A..= fmap (\(_, _, d) -> d) frozen
       , "self_report" A..= snapDayReport before
       , "E_day" A..= snapDayEffort before, "read_min" A..= snapDayUsed before
       , "U_end" A..= snapU after, "debt_end" A..= snapDebt after, "R_end" A..= snapR after ]

historyShown :: RunEnv -> UTCTime -> Run -> Double -> Ledger -> [Proposal] -> IO ()
historyShown env now r seed lg props =
  let RunId rid = runId r
  in appendHistory env now "choices.jsonl"
       [ "kind" A..= ("shown" :: T.Text), "run" A..= rid, "slot" A..= runSlot r, "segment" A..= segKeyText (runSeg r)
       , "at" A..= iso8601Show now, "seed" A..= seed
       , "read_quota" A..= quotaNow defaultParams lg, "activity_room" A..= activityRoom defaultParams lg
       , "candidates" A..= [ A.object [ "id" A..= prId pr, "origin" A..= fmap originText (prOrigin pr)
                                    , "value" A..= prValue pr, "weight" A..= prWeight pr, "picked" A..= prPicked pr ]
                          | pr <- props ] ]

historyOutcome :: RunEnv -> UTCTime -> Run -> CompletionKind -> Maybe LandingFile -> IO ()
historyOutcome env now r how mlf =
  let RunId rid = runId r
      unitOrNull = fmap unitValue
  in appendHistory env now "choices.jsonl"
       ([ "kind" A..= ("outcome" :: T.Text), "run" A..= rid, "slot" A..= runSlot r, "at" A..= iso8601Show now, "how" A..= completionText how ]
        ++ case mlf of
             Nothing -> []
             Just lf ->
               [ "review" A..= lfReview lf
               , "read" A..= [ A.object [ "id" A..= riMaterial it, "origin" A..= originText (riOrigin it), "minutes" A..= riMinutes it
                                        , "interest" A..= unitOrNull (riInterest it), "burden" A..= unitOrNull (riBurden it) ]
                             | it <- lfItems lf ]
               , "worked" A..= [ A.object [ "id" A..= wiMaterial w, "origin" A..= originText (wiOrigin w), "minutes" A..= wiMinutes w
                                          , "reported" A..= lookup (wiMaterial w) (lfReported lf)
                                          , "interest" A..= unitOrNull (wiInterest w), "burden" A..= unitOrNull (wiBurden w) ]
                               | w <- lfWorks lf ]
               , "willing" A..= fmap stepCode (lfStep lf)
               , "rechoice" A..= fmap (\x -> case x of { KeepGoing -> "keep"; LetGo -> "let_go" } :: T.Text) (lfRechoice lf)
               , "self_report" A..= unitOrNull (lfSelfReport lf) ])
  where
    stepCode st = case st of
      Stay Continue -> "continue"
      Stay Revisit -> "revisit"
      Stay Unsure -> "unsure"
      Leave Enough -> "enough"
      Leave RestFirst -> ("rest" :: T.Text)

historySegmentEnd :: RunEnv -> UTCTime -> Segment -> EndReason -> IO ()
historySegmentEnd env now seg why =
  appendHistory env now "choices.jsonl"
    [ "kind" A..= ("segment_end" :: T.Text), "segment" A..= segKeyText (segKey seg), "at" A..= iso8601Show now
    , "reason" A..= show why, "slots" A..= segSlots seg, "failures" A..= segFailures seg ]


recordCompletion :: RunEnv -> UTCTime -> Run -> Phase -> Observation -> Maybe LandingFile -> IO ()
recordCompletion env now r ph o mlf = do
  let path = reDir env </> "done.jsonl"
      RunId rid = runId r
      asked = case ph of { Settling _ _ _ -> True; _ -> False }
      how :: CompletionKind
      how = case (o, mlf) of
        (Arrived _ _, Just lf) | isJust (lfReview lf) -> NeedsReview
        (Arrived _ _, _) | asked -> Interrupted
        (Arrived _ _, _) -> Completed
        (Throttled _, _) -> RateLimited
        _ | asked -> Interrupted
        _ -> Failed
  old <- readDone (reDir env) now
  let sameRun object = case KM.lookup "run" object of
        Just (A.Number n) -> n == fromIntegral rid
        _ -> False
  unless (any sameRun (doneRows old)) $ do
    land <- loadObject (runDirOf (reWork env) r </> "landing.json")
    lo <- case land of
      Got x -> pure (Just x)
      Absent -> pure Nothing
      Bad _ | how == NeedsReview -> pure Nothing
      Bad why -> invalidFile (runDirOf (reWork env) r </> "landing.json") why
    let txt k = maybe A.Null (maybe A.Null A.String . textField k) lo
        line = A.object
          [ "run" A..= rid, "slot" A..= runSlot r
          , "start" A..= iso8601Show (runStartedAt r), "end" A..= iso8601Show now
          , "how" A..= completionText how, "review" A..= fmap lfReview mlf
          , "materials" A..= maybe [] (\lf -> [ A.object ["id" A..= riMaterial it, "minutes" A..= riMinutes it] | it <- lfItems lf ]) mlf
          , "works" A..= maybe [] (\lf -> [ A.object ["id" A..= wiMaterial w, "minutes" A..= wiMinutes w, "reported" A..= lookup (wiMaterial w) (lfReported lf)] | w <- lfWorks lf ]) mlf
          , "material" A..= txt "material", "bookmark" A..= txt "bookmark" ]
    writeGood path (BL.fromStrict (doneBytes old) <> A.encode line <> "\n")
    historyOutcome env now r how mlf

data CompletionKind = Completed | Interrupted | Failed | NeedsReview | RateLimited | OtherCompletion Text
  deriving (Eq, Show)

completionText :: CompletionKind -> Text
completionText Completed = "completed"
completionText Interrupted = "interrupted"
completionText Failed = "failed"
completionText NeedsReview = "needs_review"
completionText RateLimited = "throttled"
completionText (OtherCompletion value) = value

completionOf :: Text -> CompletionKind
completionOf "completed" = Completed
completionOf "interrupted" = Interrupted
completionOf "failed" = Failed
completionOf "needs_review" = NeedsReview
completionOf "throttled" = RateLimited
completionOf value = OtherCompletion value

data PieceStatus = Writing | Resting | Done | Dropped | OtherStatus Text
  deriving (Eq, Show)

pieceStatusOf :: Text -> PieceStatus
pieceStatusOf "writing" = Writing
pieceStatusOf "resting" = Resting
pieceStatusOf "done" = Done
pieceStatusOf "dropped" = Dropped
pieceStatusOf value = OtherStatus value

pieceStatusText :: PieceStatus -> Text
pieceStatusText Writing = "writing"
pieceStatusText Resting = "resting"
pieceStatusText Done = "done"
pieceStatusText Dropped = "dropped"
pieceStatusText (OtherStatus value) = value

pieceStatusWord :: PieceStatus -> Text
pieceStatusWord Writing = "書きかけ"
pieceStatusWord Resting = "置いてある"
pieceStatusWord Done = "書き終えた"
pieceStatusWord Dropped = "やめた"
pieceStatusWord (OtherStatus value) = value
