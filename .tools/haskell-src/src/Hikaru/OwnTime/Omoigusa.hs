{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE ScopedTypeVariables #-}
module Hikaru.OwnTime.Omoigusa
  ( omoigusaDir, renderPiece, readPiece, keepPieces, retryPieces, Backlog(..), waitingPieces, stagePieces, mapPieces, nemonogatariDir
  ) where

import Control.Monad (foldM, forM, forM_, unless)
import Crypto.Hash (Digest, SHA256, hash)
import qualified Data.Aeson as A
import qualified Data.Aeson.KeyMap as KM
import qualified Data.ByteString as B
import qualified Data.ByteString.Lazy as BL
import Data.Either (partitionEithers)
import Data.List (isSuffixOf, nub, sort)
import Data.Maybe (fromMaybe, isJust, isNothing, listToMaybe)
import Data.Scientific (toBoundedInteger)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time (UTCTime)
import Data.Time.Format.ISO8601 (iso8601ParseM, iso8601Show)
import Hikaru.Config (Config(dataRoot))
import Hikaru.OwnTime.Engine (wiMaterial)
import Hikaru.OwnTime.Michikusa
import Hikaru.OwnTime.Records
import Hikaru.OwnTime.Runtime
import Hikaru.OwnTime.Store hiding (count)
import Hikaru.OwnTime.Trigger
import qualified Hikaru.Store.Coordinator as Store
import System.Directory (canonicalizePath, createDirectoryIfMissing, doesFileExist, getHomeDirectory, listDirectory, removeFile)
import System.Environment (lookupEnv)
import System.FilePath ((</>), takeDirectory)

--

omoigusaDir :: RunEnv -> FilePath
omoigusaDir env = dataRoot (reConfig env) </> ".思ひ草"

--
keepPieces :: RunEnv -> UTCTime -> Run -> LandingFile -> IO [(MaterialId, Int)]
keepPieces env now r lf = do
  earlier <- filter ((< runNumber (runId r)) . waitingNumber) <$> waitingPieces env
  (kept, waiting) <- storePieces env now (const True) True (concatMap waitingIds earlier) r lf
  setWaiting env r waiting
  pure kept

runNumber :: RunId -> Int
runNumber (RunId n) = n

readPiece :: RunEnv -> T.Text -> IO PieceRead
readPiece env name = do
  piece <- readSealedJson (omoigusaDir env </> (T.unpack name ++ ".json.b64"))
  pure $ case piece of
    PieceLoaded o | Just why <- oddPiece name o -> PieceBroken why
    _ -> piece

oddPiece :: T.Text -> A.Object -> Maybe String
oddPiece name o = listToMaybe $
  [ "id does not match the file name" | textField "id" o /= Just name ]
  ++ [ "expected a list of drafts, each with its text" | not (listOf draftLike (KM.lookup "drafts" o)) ]
  ++ [ "expected a list of run numbers" | maybe False (not . runNumbers) (KM.lookup "kept_runs" o) ]
  ++ [ "expected a list of runs" | maybe False (not . listOf (const True) . Just) (KM.lookup "runs" o) ]
  ++ [ "expected text in " ++ show k | k <- ["kind", "title", "origin", "status"], not (textual False (KM.lookup k o)) ]
  ++ [ "expected text or null in " ++ show k | k <- ["memo", "how_to_run", "shown", "md_sha256"], not (textual True (KM.lookup k o)) ]
  where
    listOf good value = case value of
      Just (A.Array xs) -> and [ case x of { A.Object d -> good d; _ -> False } | x <- foldr (:) [] xs ]
      _ -> False
    draftLike d = isJust (textField "text" d)
    runNumbers value = case value of
      A.Array xs -> and [ case x of { A.Number n -> isJust (toBoundedInteger n :: Maybe Int); _ -> False } | x <- foldr (:) [] xs ]
      _ -> False
    textual nullable value = case value of { Nothing -> True; Just (A.String _) -> True; Just A.Null -> nullable; _ -> False }

pendingPath :: RunEnv -> Run -> FilePath
pendingPath env r = runDirOf (reWork env) r </> "pieces.pending"

setWaiting :: RunEnv -> Run -> [MaterialId] -> IO ()
setWaiting env r [] = maybe () id <$> missingAsNothing (removeFile (pendingPath env r))
setWaiting env r waiting = writeAtomic (pendingPath env r) (BL.fromStrict (TE.encodeUtf8 (T.unlines
  (T.pack (show (runSlot r) ++ " " ++ iso8601Show (runStartedAt r)) : map materialText waiting))))

data Backlog
  = Queued { waitingRun :: Run, waitingIds :: [MaterialId] }
  | Unclear { unclearRun :: Int, unclearWhy :: String, waitingIds :: [MaterialId] }

waitingNumber :: Backlog -> Int
waitingNumber (Queued r _) = runNumber (runId r)
waitingNumber (Unclear n _ _) = n

waitingPieces :: RunEnv -> IO [Backlog]
waitingPieces env = do
  names <- maybe [] id <$> missingAsNothing (listDirectory (reWork env </> "runs"))
  fmap concat $ forM (sort [ read n :: Int | n <- names, not (null n), all (`elem` ['0' .. '9']) n ]) $ \n -> do
    let path = reWork env </> "runs" </> show n </> "pieces.pending"
    body <- missingAsNothing (B.readFile path)
    landing <- maybe (pure Absent) (const (loadObject (takeDirectory path </> "landing.json"))) body
    let named = case landing of
          Got o | Just (A.Array ws) <- KM.lookup "works" o -> nub [ MaterialId i | A.Object w <- foldr (:) [] ws, Just i <- [textField "piece_id" w] ]
          _ -> []
        written i = validPieceId i && not (T.null (T.strip i)) && (null named || MaterialId i `elem` named)
    case T.lines <$> (either (const Nothing) Just . TE.decodeUtf8' =<< body) of
      Nothing | isNothing body -> pure []
      Just (first : ids) | [slot, at] <- words (T.unpack first), not (null slot), all (`elem` ['0' .. '9']) slot
                         , Just t <- iso8601ParseM at, not (null ids), all written ids ->
        pure [Queued (Run (RunId n) (SegKey t OutingSession) (read slot) t) (map MaterialId ids)]
      _ -> pure [Unclear n (path ++ " 读不懂（应为一行「第几格 开始时间」，之后每行一个篇名，都是这一格 landing.json 里的）") named]

retryPieces :: RunEnv -> UTCTime -> [RunId] -> [MaterialId] -> (Run -> [(MaterialId, Int)] -> IO ()) -> IO ()
retryPieces env now skip newer deliver = do
  everything <- waitingPieces env
  (blocked, stored) <- foldM retry ([], []) [ w | w <- everything, RunId (waitingNumber w) `notElem` skip ]
  let final = [ (r, [ k | k@(pid, _) <- kept, pid `notElem` blocked, pid `notElem` newer, pid `notElem` concatMap keptIn later ])
              | ((r, kept, _), later) <- zip stored (drop 1 (iterate (drop 1) stored)) ]
  forM_ final $ \(r, kept) -> unless (null kept) (deliver r kept)
  forM_ stored $ \(r, _, left) -> setWaiting env r left
  where
    keptIn (_, kept, _) = map fst kept
    retry (blocked, stored) (Unclear _ _ ids) = pure (blocked ++ ids, stored)
    retry (blocked, stored) (Queued r ids) = do
      let ready = [ pid | pid <- ids, pid `notElem` blocked ]
      landing <- readLanding ExitConfirmed now (runDirOf (reWork env) r)
      case landing of
        Just lf | isNothing (lfReview lf), not (null ready) -> do
          (kept, _) <- storePieces env now (`elem` ready) False [] r lf
          let left = [ pid | pid <- ids, pid `notElem` map fst kept ]
          numberDrafts env now r kept
          pure (blocked ++ left, if null kept then stored else stored ++ [(r, kept, left)])
        _ -> pure (blocked ++ ids, stored)

keptRuns :: A.Object -> [Int]
keptRuns o = nub (numbers (KM.lookup "kept_runs" o) ++ concat [ numbers (KM.lookup "run" x) | k <- ["drafts", "runs"], Just (A.Array xs) <- [KM.lookup k o], A.Object x <- foldr (:) [] xs ])
  where
    numbers value = case value of
      Just (A.Array xs) -> concatMap (numbers . Just) (foldr (:) [] xs)
      Just (A.Number n) | Just i <- toBoundedInteger n -> [i]
      _ -> []

draftsUpTo :: Int -> A.Object -> Int
draftsUpTo rid o = case KM.lookup "drafts" o of
  Just (A.Array xs) -> length [ () | A.Object d <- foldr (:) [] xs, not (later (KM.lookup "run" d)) ]
  _ -> 0
  where later run = case run of { Just (A.Number n) -> n > fromIntegral rid; _ -> False }

storePieces :: RunEnv -> UTCTime -> (MaterialId -> Bool) -> Bool -> [MaterialId] -> Run -> LandingFile -> IO ([(MaterialId, Int)], [MaterialId])
storePieces env now wanted tell behind r lf = do
  let rdir = runDirOf (reWork env) r
      RunId rid = runId r
      dir = omoigusaDir env
      okIds = map wiMaterial (lfWorks lf)
  createDirectoryIfMissing True dir
  let named = [ (pid, x) | x <- lfWorkRaw lf, Just pid <- [wdId x], pid `elem` okIds, wanted pid ]
  results <- forM [ (pid, [ x | (p, x) <- named, p == pid ]) | pid <- nub (map fst named) ] $ \(pid, xs) -> do
    let jsonPath = dir </> (T.unpack (materialText pid) ++ ".json.b64")
        wait why = do
          if tell
            then runLog (reDir env) now ("思ひ草「" ++ T.unpack (materialText pid) ++ "」" ++ why ++ "：不覆盖，这一篇先挂起，稿留在作业场 " ++ rdir ++ "，之后每分钟再试")
            else pure ()
          pure (Left pid)
    let renderedPath = dir </> (T.unpack (materialText pid) ++ ".md.b64")
    case xs of
     [x] | pid `notElem` behind -> withRunRecord env renderedPath $ \store ->
      Store.withRecordLock store False jsonPath $ \_ -> do
        let field' get = maybe A.Null A.String (get x)
        oldRead <- readPiece env (materialText pid)
        case oldRead of
         PieceBroken why -> wait ("的档读不开（" ++ why ++ "）")
         PieceLoaded o | rid `elem` keptRuns o -> pure (Right (pid, draftsUpTo rid o))
                       | any (> rid) (keptRuns o) -> wait "后面的格已经先存进去了，这一稿排不回原来的位置"
         _ -> do
           let old = loadedOr oldRead
           rendered <- missingAsNothing (readRecordBytes renderedPath)
           draftRead <- case wdFile x of
             Just (Left why) -> pure (Left why)
             Just (Right rel) -> do
               target <- canonicalizePath (rdir </> T.unpack rel)
               base <- canonicalizePath rdir
               if not ((base ++ "/") `isPrefixOfS` target) then pure (Left ("draft 不是作业场里的文件：" ++ T.unpack rel)) else do
                 there <- filePresent target
                 if not there then pure (Left ("稿件找不到：" ++ target)) else do
                   bytes <- B.readFile target
                   pure (Right (Just (T.unpack rel, TE.decodeUtf8With (\_ _ -> Just '?') bytes)))
             Nothing -> pure (Right Nothing)
           let draftText = either (const Nothing) id draftRead
               prevDrafts = case old >>= KM.lookup "drafts" of { Just (A.Array ds) -> foldr (:) [] ds; _ -> [] }
               lastText = case reverse prevDrafts of { (A.Object d : _) -> textField "text" d; _ -> Nothing }
               sameRun = any (\d -> case d of { A.Object o' -> KM.lookup "run" o' == Just (A.toJSON rid); _ -> False }) prevDrafts
               newDraft = case draftText of
                 Just (file, t) | Just t /= lastText, not sameRun -> Just (A.object
                   [ "at" A..= iso8601Show (runStartedAt r), "run" A..= rid, "file" A..= takeFileNameS file, "text" A..= t
                   , "change" A..= field' wdChange ])
                 _ -> Nothing
               drafts = prevDrafts ++ maybe [] pure newDraft
               prevRuns = case old >>= KM.lookup "runs" of { Just (A.Array rs) -> foldr (:) [] rs; _ -> [] }
               runAlready = any (\v -> case v of { A.Object o' -> KM.lookup "run" o' == Just (A.toJSON rid); _ -> False }) prevRuns
               newRun = case wdRan x of
                 Just b | not runAlready -> Just (A.object
                   [ "run" A..= rid, "at" A..= iso8601Show (runStartedAt r), "draft" A..= length drafts
                   , "ran" A..= b, "note" A..= field' wdRunNote ])
                 _ -> Nothing
               runsL = prevRuns ++ maybe [] pure newRun
               keep get k dflt = case get x of
                 Just t -> A.String t
                 Nothing -> fromMaybe dflt (old >>= KM.lookup k)
               body = KM.fromList
                 [ ("id", A.toJSON pid)
                 , ("kind", keep wdKind "kind" (A.String "writing"))
                 , ("title", keep wdTitle "title" (A.toJSON pid))
                 , ("origin", keep wdOrigin "origin" (A.String "mine"))
                 , ("from", fromMaybe (A.String (T.pack ("run-" ++ show rid))) (old >>= KM.lookup "from"))
                 , ("status", keep (fmap pieceStatusText . wdStatus) "status" (A.String "writing"))
                 , ("memo", keep wdMemo "memo" A.Null)
                 , ("how_to_run", keep wdHowToRun "how_to_run" A.Null)
                 , ("shown", fromMaybe A.Null (old >>= KM.lookup "shown"))
                 , ("drafts", A.toJSON drafts)
                 , ("runs", A.toJSON runsL)
                 , ("kept_runs", A.toJSON (maybe [] keptRuns old ++ [rid])) ]
               text = TE.encodeUtf8 (renderPiece body)
               piece = KM.insert "md_sha256" (A.toJSON (digest text)) body
               ours bytes = Just bytes == (TE.encodeUtf8 . renderPiece <$> old)
                 || Just (digest bytes) == (old >>= textField "md_sha256") || bytes == text
           if either (const True) (const False) draftRead then wait ("的" ++ either id (const "") draftRead) else
            if not (maybe True (either (const False) ours) rendered)
             then wait ("的阅读版和原稿对不上，可能在时守之外改过（改回去，或把 " ++ renderedPath ++ " 移开，就会自动补存）")
             else do
               Store.backup store jsonPath
               Store.backup store renderedPath
               writeTextRecord renderedPath (renderPiece body)
               writeSealed jsonPath (BL.toStrict (A.encode (A.Object piece)))
               runLog (reDir env) now ("思ひ草「" ++ T.unpack (materialText pid) ++ "」" ++ (if isJust newDraft then "存了第 " ++ show (length drafts) ++ " 稿" else "没有新的稿（只更新了状态和覚え書き）"))
               pure (Right (pid, draftsUpTo rid body))
     [_] -> wait "前面的格还有没存进去的稿，排在它后面"
     _ -> wait "在同一份 landing.json 里写了不止一次，不知道以哪条为准"
  pure ([ x | Right x <- results ], [ pid | Left pid <- results ])
  where
    digest bytes = T.pack (show (hash bytes :: Digest SHA256))
    isPrefixOfS a b = take (length a) b == a
    takeFileNameS = reverse . takeWhile (/= '/') . reverse

renderPiece :: A.Object -> T.Text
renderPiece o =
  let t k = fromMaybe "" (textField k o)
      statusWord = pieceStatusWord (pieceStatusOf (t "status"))
      kindWord = if t "kind" == "making" then "作るもの" else "書くもの"
      drafts = case KM.lookup "drafts" o of { Just (A.Array ds) -> [ d | A.Object d <- foldr (:) [] ds ]; _ -> [] }
      n = length drafts
      line i d = "- 第 " <> T.pack (show i) <> " 稿（" <> T.take 16 (fromMaybe "" (textField "at" d)) <> "）："
                 <> fromMaybe "（改めの一言なし）" (textField "change" d)
      runs = case KM.lookup "runs" o of { Just (A.Array rs) -> [ x | A.Object x <- foldr (:) [] rs ]; _ -> [] }
      runLine x = "- " <> T.take 16 (fromMaybe "" (textField "at" x)) <> "、第 " <> T.pack (maybe "?" (\v -> case v of { A.Number count -> show (truncate count :: Int); _ -> "?" }) (KM.lookup "draft" x)) <> " 稿を走らせた："
                  <> (case KM.lookup "ran" x of { Just (A.Bool True) -> "動いた（モデルの申告）"; Just (A.Bool False) -> "動かなかった（モデルの申告）"; _ -> "？" })
                  <> maybe "" ("。" <>) (textField "note" x)
      current = case reverse drafts of
        (d : _) -> "## いまの稿（第 " <> T.pack (show n) <> " 稿、" <> fromMaybe "" (textField "file" d) <> "）\n\n" <> fromMaybe "" (textField "text" d) <> "\n"
        [] -> "（まだ稿がない）\n"
  in T.unlines $
       [ "# " <> t "title" <> "（" <> kindWord <> "、" <> statusWord <> "）", "" ]
       ++ [ "覚え書き：" <> t "memo" | not (T.null (t "memo")) ]
       ++ [ "走らせ方：" <> t "how_to_run" | not (T.null (t "how_to_run")) ]
       ++ [ "ユーザーに見せた：" <> t "shown" | not (T.null (t "shown")) ]
       ++ [ "", current, "## 稿のうつりかわり", "" ]
       ++ zipWith line [1 :: Int ..] drafts
       ++ (if null runs then [] else [ "", "## 試し", "" ] ++ map runLine runs)

nemonogatariDir :: IO FilePath
nemonogatariDir = fromMaybe "" <$> lookupEnv "HIKARU_NEMONOGATARI"

stagePieces :: RunEnv -> UTCTime -> FilePath -> IO ([(T.Text, T.Text, PieceStatus)], [T.Text])
stagePieces env now rdir = do
  nemo <- nemonogatariDir
  fmap partitionEithers $ mapPieces env $ \entry -> case entry of
   Left (name, why) -> do
    runLog (reDir env) now ("思ひ草「" ++ T.unpack name ++ "」的原稿读不开（" ++ why ++ "）：这一篇不抄进作业场，文件原样留着")
    pure [Right name]
   Right o -> fmap (map Left) $ do
    returned <- case textField "id" o of
      Just pid | not (null nemo), textField "kind" o == Just "nemonogatari" -> doesFileExist (nemo </> "検査" </> (T.unpack pid ++ ".txt"))
      _ -> pure False
    let st = pieceStatusOf (fromMaybe "writing" (textField "status" o))
    case textField "id" o of
      Just pid | st `elem` [Writing, Resting] || (returned && st == Done) -> do
        let pdir = rdir </> "思ひ草" </> T.unpack pid
            drafts = case KM.lookup "drafts" o of { Just (A.Array ds) -> [ d | A.Object d <- foldr (:) [] ds ]; _ -> [] }
        createDirectoryIfMissing True pdir
        case reverse drafts of
          (d : _) | Just txt <- textField "text" d ->
            B.writeFile (pdir </> T.unpack (fromMaybe "draft.md" (textField "file" d))) (TE.encodeUtf8 txt)
          _ -> pure ()
        B.writeFile (pdir </> "覚え書き.md") (TE.encodeUtf8 (fromMaybe "" (textField "memo" o)))
        pure [(pid, fromMaybe pid (textField "title" o), pieceStatusOf (fromMaybe "writing" (textField "status" o)))]
      _ -> pure []


-- Keep each read adjacent to its action; staging writes before the next read.
-- An unreadable original is handed over by name with the reason: every caller
-- has to say so, and none may treat it as absent.
mapPieces :: RunEnv -> (Either (T.Text, String) A.Object -> IO [a]) -> IO [a]
mapPieces env action = do
  let dir = omoigusaDir env
  names <- maybe [] id <$> missingAsNothing (listDirectory dir)
  fmap concat $ forM [ n | n <- sort names, ".json.b64" `isSuffixOf` n ] $ \n -> do
    let name = T.dropEnd (T.length ".json.b64") (T.pack n)
    piece <- readPiece env name
    case piece of
      PieceMissing -> pure []
      PieceLoaded object -> action (Right object)
      PieceBroken why -> action (Left (name, why))

