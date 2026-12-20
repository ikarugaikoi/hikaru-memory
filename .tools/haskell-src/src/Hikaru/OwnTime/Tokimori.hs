{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE ScopedTypeVariables #-}
-- Monitor state and recovery records.
--   stuck = {markerVersion:1, failures:[{worker,fault:{file,reason},first,
--             latest,consecutive,event}]}. Workers are Check / Run / Launch / Talk.
--   Only the successful worker clears its entry. Resumed is recorded in run.log
--   and health.json before the last entry's removal deletes stuck. A repeated
--   identical fault increments consecutive without generating another alert.
--   health.json = {version:1,events:[{serial,owner,at,kind,problem,method,broken}],
--                  attempts:[{by,cause,repairs}]}.
--   EventKind = Stopped | AutoRecovered | Resumed. Monotone serials, not clock
--   strings, identify notices. Timestamps are UTC; low-level reasons are English.
--   notified/mezame.json is the last delivered session-start serial;
--   notified/oshirase-<SHA256(session id)>.json is each conversation's receipt.
--   Receipts advance only after output. No event means no notification writes.
--
-- Cache / talk repairs rescan original transcripts before replacing anything;
-- presence resets to no entry. Runner resets to idle only after lsof and PID
-- checks prove no child remains, retaining unused IDs above work / done / ledger.
-- engine.json, state.json and done.jsonl keep a .good last committed version,
-- atomically written under the same runner.lock / check.lock as the body.
-- Completion repair proves each damaged row from .good and preserves EVERY
-- good row byte-for-byte. Only a genuinely unfinished final JSON row is dropped.
-- Other IO errors do not authorize replacement; launchd keeps its minute retry.
-- The same fault can be repaired three consecutive times. A fourth recurrence
-- stops for manual repair. Only an invocation without that worker's repair resets
-- the streak; successfully repairing a file does not itself reset the streak.
--
-- A repair stages <file>.repair, preserves the exact bad bytes in
-- broken/<UTC timestamp>-<event serial>-<original name>, and stores
-- <file>.repair.json = {repairEvent,replacementDigest,originalDigest}. Only then is the body
-- atomically replaced. A crash leaves either the old body or the new body, never
-- an absent body mistaken for an initial state. The same loader finishes a
-- pending receipt (and run.log) on retry. Archives and .good files are not deleted.
-- Business locks are outermost; health.lock is innermost. Shared core record
-- locks (R3), footprint terminal states (R4), StartFailures, and warning-only
-- learning-history writes keep their existing contracts.
--

--
--
--
-- （brief.md、previous.md、landing.json、footprint.md、result.json、stderr.log）。

module Hikaru.OwnTime.Tokimori
  ( run, ownsPid, spawnRun, newCandidates, nowCmd, status
  ) where

import Control.Concurrent (threadDelay)
import Control.Exception (IOException, onException, try)
import Control.Monad (foldM, forM_, unless, void, when)
import qualified Data.Aeson as A
import qualified Data.Aeson.KeyMap as KM
import qualified Data.ByteString as B
import qualified Data.ByteString.Char8 as BC
import Data.Char (isSpace)
import Data.List (intercalate, sort, isPrefixOf)
import Data.Scientific (toBoundedInteger)
import Text.Read (readMaybe)
import qualified Data.ByteString.Lazy as BL
import qualified Data.Map.Strict as Map
import Data.Maybe (fromMaybe, isJust, isNothing)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time (UTCTime, addUTCTime, defaultTimeLocale, diffUTCTime, formatTime, zonedTimeToUTC)
import Hikaru.Config (Config(..), configuredNow, loadConfig)
import Hikaru.HouseDay (houseDayDate)
import Hikaru.OwnTime.Engine
import Hikaru.OwnTime.Errors (invalidFile, operationFailed, stateFailure)
import qualified Hikaru.OwnTime.Health as H
import Hikaru.OwnTime.Recovery
import Hikaru.OwnTime.Fatigue hiding (Interrupted)
import Hikaru.OwnTime.Michikusa
import Hikaru.OwnTime.Records
import Hikaru.OwnTime.Omoigusa
import Hikaru.OwnTime.Runtime
import Hikaru.OwnTime.Store
import Hikaru.OwnTime.Trigger
import Hikaru.OwnTime.Unit
import System.Directory
import System.Environment (lookupEnv)
import System.Exit (ExitCode(..))
import System.FilePath ((</>))
import System.IO (IOMode(WriteMode), withFile)
import System.IO.Error (catchIOError, isAlreadyExistsError, isDoesNotExistError)
import System.Posix.Signals (Signal, nullSignal, sigKILL, sigTERM, signalProcess)
import System.Posix.Types (ProcessID)
import System.Process
import System.Random (randomRIO)

loadRunning :: FilePath -> UTCTime -> FilePath -> (A.Object -> Parse a) -> a -> IO a
loadRunning dir now name parse initial =
  loadHealing H.Run dir now (dir </> name) parse initial $
    if name == "runner.json"
      then Rebuild "reset runner to idle after confirming no child process; retain unused run IDs" (idleRunner dir now)
      else LastGood

loadRunner :: FilePath -> UTCTime -> IO RunnerFile
loadRunner dir now = do
  let path = dir </> "runner.json"
  H.resumeRepair dir path
  there <- filePresent path
  if there then loadRunning dir now "runner.json" parseRunner emptyRunnerFile >>= beyondUsed else do
    rf <- either (stateFailure path) pure . parseJSON parseRunner =<< idleRunner dir now
    let next = rsNextRunId (rfState rf)
    when (next > 1) $ runLog dir now ("runner.json 不见了。确认没有还在跑的子进程，从第 " ++ show next ++ " 号接着编")
    pure rf
  where
    beyondUsed rf = case rsPhase (rfState rf) of
      Vacant -> do
        used <- largestRun dir now
        let next = rsNextRunId (rfState rf)
        if next > used then pure rf else do
          runLog dir now ("runner.json 里的下一个号 " ++ show next ++ " 已经用过，改从第 " ++ show (used + 1) ++ " 号接着编")
          pure rf { rfState = (rfState rf) { rsNextRunId = used + 1 } }
      _ -> pure rf

-- lsof enumerates open files and working directories in a private run tree.
-- Any live holder or diagnostic means absence has NOT been established.
nobodyIn :: FilePath -> IO Bool
nobodyIn tree = do
  (code, out, err) <- readProcessWithExitCode "/usr/sbin/lsof" ["-n", "-P", "+D", tree, "-Fp"] ""
  let parsePid ('p':digits)
        | not (null digits), all (\c -> c >= '0' && c <= '9') digits
        , Just pid <- (readMaybe digits :: Maybe Integer)
        , pid > 0, pid <= fromIntegral (maxBound :: ProcessID) = Just (fromIntegral pid)
      parsePid _ = Nothing
  case traverse parsePid (lines out) of
    Just [] -> pure (null err && code == ExitFailure 1)
    Just pids | null err, code == ExitSuccess -> not . or <$> mapM alive pids
    _ -> pure False

idleRunner :: FilePath -> UTCTime -> IO B.ByteString
idleRunner dir now = do
  let runs = dir </> "work" </> "runs"
  idle <- nobodyIn runs
  unless idle $ stateFailure (dir </> "runner.json") "cannot confirm absence of child processes; runner was not reset"
  largest <- largestRun dir now
  let fresh = emptyRunnerFile { rfState = initialRunner { rsNextRunId = largest + 1 } }
  pure (BL.toStrict (A.encode (runnerValue fresh)))

largestRun :: FilePath -> UTCTime -> IO Int
largestRun dir now = do
  names <- listDirectory (dir </> "work" </> "runs")
  completed <- readDone dir now
  ledger <- loadHealing H.Run dir now (dir </> "engine.json") (parseLedger defaultParams)
    (ledgerStart defaultParams now now) LastGood
  let ids = [n | name <- names, Just n <- [readMaybe name :: Maybe Int]]
         ++ [n | object <- doneRows completed, Just (A.Number value) <- [KM.lookup "run" object]
                , Just n <- [toBoundedInteger value]] ++ lgSettled ledger
      largest = maximum (0:ids)
  when (largest == maxBound) $ stateFailure (dir </> "runner.json") "run ID space is exhausted"
  pure largest

settleLedger :: RunEnv -> UTCTime -> UTCTime -> Period -> Phase -> Observation -> Maybe (Run, LandingFile) -> [NewCandidate] -> Ledger -> IO (Ledger, Room)
settleLedger env now dayStart period phase obs landed news lg0 = do
  let p = defaultParams
      note = mapM_ (runLog (reDir env) now)
  let childAlive = case (phase, obs) of
        (Vacant, _) -> False
        (_, StillRunning) -> True
        _ -> False
  lg1 <- case landed of
    Just (r, lf) ->
      let RunId rid = runId r
          rp = Report (lfItems lf) (lfStep lf) (lfRechoice lf) (runStartedAt r) (lfSelfReport lf) (lfWorks lf)
          (l, ns) = landing p news now rid rp lg0
      in note ns >> pure l
    Nothing -> pure lg0
  let crossDays l
        | childAlive = pure l
        | lgDayStart l < dayStart = do
            let next = addUTCTime 86400 (lgDayStart l)
                boundary = if next > now then dayStart else next
                (l', ns, before) = dayEndWith p news boundary l
            note ns
            historyDay env now (lgDayStart l) (snapshotFatigue before) (snapshotFatigue (enFatigue (lgEngine l')))
            crossDays l'
        | otherwise = pure l
  lg2a <- crossDays lg1
  let keyOf (PeriodOpen k) = Just (segKeyText k)
      keyOf (PeriodPaused k) = Just (segKeyText k)
      keyOf PeriodClosed = Nothing
      keyOf PeriodUnknown = Nothing
  lg2 <- case (lgInSegment lg2a, lgSegment lg2a, keyOf period) of
    (True, Just old, Just new) | old /= new, not childAlive ->
      let (l, ns) = segmentEnd p news now lg2a in note ("段的键变了，先结旧段" : ns) >> pure l
    _ -> pure lg2a
  (lg3, room) <- case (period, phase, isJust landed) of
    (PeriodClosed, _, _)
      | childAlive -> pure (lg2, NoRoom)
      | lgInSegment lg2 -> let (l, ns) = segmentEnd p news now lg2 in note ns >> pure (l, NoRoom)
      | otherwise -> let (l, ns) = passTime p Outside news now lg2 in note ns >> pure (l, NoRoom)
    (PeriodUnknown, Vacant, _) ->
      let (l, ns) = passTime p (if lgInSegment lg2 then PausedMode else Outside) news now lg2 in note ns >> pure (l, NoRoom)
    (PeriodPaused _, Vacant, _) ->
      let (l, ns) = passTime p (if lgInSegment lg2 then PausedMode else Outside) news now lg2 in note ns >> pure (l, NoRoom)
    (PeriodOpen key, Vacant, _)
      | not (lgInSegment lg2) -> do
          talk <- readTalk (reDir env)
          let (l, roomMin, ns) = segmentStart p (segKeyText key) (tfRecent talk) news now lg2
          note ns
          pure (l, roomOf l roomMin)
      | otherwise -> let (l, ns) = passTime p OpenMode news now lg2 in note ns >> pure (l, roomOf l (roomNow p l))
    _ -> pure (lg2, NoRoom)
  H.writeGood (reDir env </> "engine.json") (A.encode (ledgerValue lg3))
  pure (lg3, room)
  where
    roomOf l r =
      let resting = maybe False (> now) (lgRestUntil l)
      in if r >= 5 && activityRoom defaultParams l >= 5 && not resting then HasRoom else NoRoom

applyTick :: RunEnv -> UTCTime -> UTCTime -> Period -> Observation -> Maybe LandingFile -> RunnerFile -> IO (RunnerFile, [Action], Ledger)
applyTick env now dayStart period obs landingFile rf = do
  news <- newCandidates env
  lg0 <- loadRunning (reDir env) now "engine.json" (parseLedger defaultParams) (ledgerStart defaultParams now dayStart)
  let landed = case (rsPhase (rfState rf), obs, landingFile) of
        (ph, Arrived rid _, Just lf) | Just r <- currentRun ph, runId r == rid -> Just (r, lf)
        _ -> Nothing
  forM_ landed $ \(_, lf) -> forM_ (lfReview lf) $ \why ->
    runLog (reDir env) now ("待核对：" ++ why ++ "。这一格不入账，落点原样留着，这一段先停，等人看")
  (lg, room) <- settleLedger env now dayStart period (rsPhase (rfState rf)) obs landed news lg0
  let activeRun = case obs of
        StillRunning -> runId <$> currentRun (rsPhase (rfState rf))
        _ -> Nothing
  retryPieces env now (maybe [] pure activeRun ++ [ runId r | Just (r, _) <- [landed] ])
    [ pid | Just (_, lf) <- [landed], isNothing (lfReview lf), Just pid <- map wdId (lfWorkRaw lf) ] (handOverStories env now)
  forM_ landed $ \(r, lf) -> do
    keepFootprint env now r
    when (isNothing (lfReview lf)) $ do
      drafts <- keepPieces env now r lf
      keepStructured env now r lf drafts
      handOverStories env now r drafts
  retryFootprints env now activeRun
  case (rsPhase (rfState rf), obs) of
    (ph, o) | Just r <- currentRun ph, ended o r -> recordCompletion env now r ph o (fmap snd landed)
    _ -> pure ()
  let (st', acts, notes) = tick defaultParams (Tick now period obs room) (rfState rf)
  forM_ notes (runLog (reDir env) now)
  case (rsSegment (rfState rf), rsSegment st') of
    (old, Just seg) | Just why <- segEnded seg
                    , maybe True (\o -> segKey o /= segKey seg || isNothing (segEnded o)) old -> historySegmentEnd env now seg why
    _ -> pure ()
  let pid' = case rsPhase st' of { Vacant -> Nothing; _ -> rfPid rf }
      rf' = rf { rfState = st', rfPid = pid' }
  writeRunner (reDir env) rf'
  pure (rf', acts, lg)
  where
    currentRun (Running r) = Just r
    currentRun (Settling r _ _) = Just r
    currentRun Vacant = Nothing
    ended o r = case o of
      Arrived rid _ -> rid == runId r
      Vanished -> True
      Throttled _ -> True
      NotRunning -> True
      StillRunning -> False

waitRun :: RunEnv -> ProcessHandle -> ProcessID -> Run -> Maybe UTCTime -> RunnerFile -> IO RunnerFile
waitRun env ph pid r askedAt rf = do
  threadDelay (10 * 1000000)
  code <- getProcessExitCode ph
  now <- zonedTimeToUTC <$> configuredNow
  dayStart <- dayStartOf now
  period <- readPeriod now (reDir env)
  case code of
    Nothing -> do
      (rf', acts, _) <- applyTick env now dayStart period StillRunning Nothing rf
      asked' <- foldM (\acc a -> case a of
                          AskStop _ -> do
                            terminateProcess ph
                            runLog (reDir env) now "给它发了停的信号"
                            pure (Just now)
                          ForceStop _ -> do
                            signalIfAlive sigKILL pid
                            runLog (reDir env) now "请停以后还不收，强行停了"
                            pure acc
                          Launch _ -> pure acc) askedAt acts
      waitRun env ph pid r asked' rf'
    Just ec -> do
      _ <- waitForProcess ph
      (obs, lf) <- exitObservation env now ExitConfirmed r
      runLog (reDir env) now ("子进程退出（" ++ show ec ++ "）")
      (rf', _, _) <- applyTick env now dayStart period obs lf rf
      pure rf'

run :: [String] -> IO ()
run _ = H.watchHealth H.Run $ do
  dir <- stateDir
  config <- loadConfig
  home <- getHomeDirectory
  tejun <- fromMaybe (codeRoot config </> ".tools" </> "haskell-src" </> "owntime" </> "手順書.md") <$> lookupEnv "HIKARU_OWNTIME_TEJUN"
  token <- fromMaybe (codeRoot config </> ".local" </> "config" </> "oauth-token") <$> lookupEnv "HIKARU_CLAUDE_TOKEN"
  let work = dir </> "work"
      env = RunEnv dir work config tejun token
  createDirectoryIfMissing True (work </> "runs")
  withLock (dir </> "runner.lock") $ do
    now <- zonedTimeToUTC <$> configuredNow
    dayStart <- dayStartOf now
    stalls <- H.readStalls dir
    tokenStillBad <- or <$> mapM (\_ -> do
      readable <- try (B.readFile token)
      case readable of
        Left (err :: IOException) -> do
          let detail = "RuntimeError: cannot read launch token: " ++ takeWhile (/= '\n') (show err)
          H.markStuck H.Launch dir now (H.Fault (Just token) detail)
          pure True
        Right _ -> H.clearStuck H.Launch dir now >> pure False)
      [s | s <- stalls, H.worker s == H.Launch, H.file (H.fault s) == Just token]
    _ <- readDone dir now
    rf0 <- loadRunner dir now
    period <- readPeriod now dir
    when (period == PeriodUnknown) $ runLog dir now "见张り的许可不明（读不了，或者五分钟以上没更新），不起新的"
    do
        (obs, lf) <- case rsPhase (rfState rf0) of
          Vacant -> pure (NotRunning, Nothing)
          Running r -> orphan env now r (rfPid rf0)
          Settling r _ _ -> orphan env now r (rfPid rf0)
        (rf1, acts, lg) <- applyTick env now dayStart period obs lf rf0
        let signalOwned r sig what = forM_ (rfPid rf1) $ \pid -> do
              mine <- ownsPid (runDirOf work r) pid
              if mine
                then do
                  signalIfAlive sig pid
                  runLog dir now what
                else runLog dir now ("pid " ++ show (fromIntegral pid :: Int) ++ " 已经不是这一格的进程，不发信号")
        forM_ acts $ \a -> case a of
          AskStop r -> signalOwned r sigTERM "给上次留下的运行发了停的信号"
          ForceStop r -> signalOwned r sigKILL "上次留下的运行请停以后还不收，强行停了"
          Launch r -> do
            started <- spawnRun env now r lg
            case started of
              StartFailed detail -> do
                _ <- applyTick env now dayStart period Vanished Nothing rf1
                runLog dir now detail
                unless (tokenStillBad && "RuntimeError: cannot read launch token:" `isPrefixOf` detail) $
                  H.markStuck H.Launch dir now (H.Fault (if "RuntimeError: cannot read launch token:" `isPrefixOf` detail then Just token else Nothing) detail)
              ChildStarted ph pid -> do
                H.clearStuck H.Launch dir now
                let rf2 = rf1 { rfPid = Just pid }
                writeRunner dir rf2
                runLog dir now ("起了 pid " ++ show (fromIntegral pid :: Int))
                _ <- waitRun env ph pid r Nothing rf2
                pure ()
  where
    orphan env now r mpid = do
      ok <- maybe (pure False) (ownsPid (runDirOf (reWork env) r)) mpid
      let rdir = runDirOf (reWork env) r
      made <- isJust <$> missingAsNothing (listDirectory rdir)
      unless (made || isJust mpid) $ runLog (reDir env) now ("第 " ++ show (runNumberOf r) ++ " 号还没建作业场就停了，没有起过子进程，按没起来收尾")
      gone <- if isJust mpid || not made then pure True else nobodyIn rdir
      unless gone $ runLog (reDir env) now ("第 " ++ show (runNumberOf r) ++ " 号的 pid 没记下，作业场里还有进程（或者查不清），先不收")
      if ok || not gone then pure (StillRunning, Nothing) else exitObservation env now ExitConfirmed r
    runNumberOf r = let RunId n = runId r in n


alive :: ProcessID -> IO Bool
alive pid = (signalProcess nullSignal pid >> pure True) `catchIOError` \err ->
  if isDoesNotExistError err then pure False else ioError err

signalIfAlive :: Signal -> ProcessID -> IO ()
signalIfAlive sig pid = signalProcess sig pid `catchIOError` \err ->
  if isDoesNotExistError err then pure () else ioError err

ownsPid :: FilePath -> ProcessID -> IO Bool
ownsPid rdir pid = do
  up <- alive pid
  if not up then pure False else do
    (code, out, _) <- readProcessWithExitCode "/usr/sbin/lsof" ["-a", "-p", show (fromIntegral pid :: Int), "-d", "cwd", "-Fn"] ""
    case code of
      ExitSuccess -> do
        canon <- canonicalizePath rdir
        pure (any (\l -> l == 'n' : canon || l == 'n' : rdir) (lines out))
      ExitFailure statusCode -> do
        stillAlive <- alive pid
        if stillAlive then operationFailed ("cannot inspect process working directory: " ++ rdir ++ " (lsof exit " ++ show statusCode ++ ")") else pure False

tameshiCommand :: RunEnv -> IO String
tameshiCommand env = do
  m <- meganeCommand env
  let py = takeWhile (/= ' ') m
  pure (py ++ " " ++ (codeRoot (reConfig env) </> ".tools" </> "haskell-src" </> "owntime" </> "tameshi.py"))

meganeCommand :: RunEnv -> IO String
meganeCommand env = do
  home <- getHomeDirectory
  given <- lookupEnv "HIKARU_MEGANE_PYTHON"
  let preferred = fromMaybe (home </> ".pyenv" </> "versions" </> "3.12.12" </> "bin" </> "python3") given
  ok <- filePresent preferred
  let py = if ok then preferred else "python3"
      script = codeRoot (reConfig env) </> ".tools" </> "haskell-src" </> "owntime" </> "megane.py"
  pure (py ++ " " ++ script)

newCandidates :: RunEnv -> IO [NewCandidate]
newCandidates env = do
  let dirF = userInboxDir env
  names <- maybe [] id <$> missingAsNothing (listDirectory dirF)
  let files = [ NewCandidate (MaterialId (T.pack ("inbox/" ++ n))) (UserInbox (dirF </> n)) | n <- sort names, take 1 n /= "." ]
  r <- missingAsNothing (B.readFile (codeRoot (reConfig env) </> ".tools" </> "haskell-src" </> "owntime" </> "読みたいもの.txt"))
  let hanging = case r of
        Nothing -> []
        Just b -> [ NewCandidate (MaterialId (T.strip name)) (fromMaybe UnknownOrigin (originOf (T.strip o)))
                   | l <- T.lines (TE.decodeUtf8With (\_ _ -> Just '?') b)
                   , not (T.null (T.strip l)), not ("#" `T.isPrefixOf` T.strip l)
                   , let (name, rest) = T.breakOn "\t" l, let o = T.drop 1 rest, not (T.null (T.strip name)) ]
  pure (files ++ hanging)


briefText :: RunEnv -> String -> Double -> UTCTime -> Run -> Ledger -> [NewCandidate] -> FilePath -> String
briefText env megane seed now r lg news rdir =
  let p = defaultParams
      e = lgEngine lg
      quota = quotaNow p lg
      used = dayUsed (enFatigue e)
      props = proposals p lg news seed
      pct w = show (round (w * 100) :: Int) ++ "%"
      line pr = (if prPicked pr then "  ★ " else "  ・ ") ++ T.unpack (materialText (prId pr)) ++ "（" ++ maybe "" (T.unpack . originWord) (prOrigin pr) ++ "。値 " ++ showD (prValue pr) ++ "、重み " ++ pct (prWeight pr) ++ "）"
      showD x = show (fromIntegral (round (x * 100) :: Int) / 100 :: Double)
      pending = case pendingLine lg of
        Just (m, FirstCrossing) -> ["線：「" ++ T.unpack (materialText m) ++ "」は、一度めの線を越えた。続けるなら landing.json の rechoice を keep に、ここでやめるなら let_go に。"]
        _ -> []
      known = Map.keys (enMaterials e)
  in unlines $
       [ "この一コマ：" ++ kindText (skKind (runSeg r)) ++ "の第 " ++ show (runSlot r) ++ " コマ。いまは " ++ clockJST now ++ "。"
       , if quota < 5
           then "きょうはもう読めない（読む枠を使い切った）。このコマは、書く・作る・休むだけ。"
           else "このコマで読んでよい量：約 " ++ show (round quota :: Int) ++ " 分ぶん（日本語なら約 " ++ show (round (quota * 650) :: Int)
                ++ " 字、中国語なら約 " ++ show (round (quota * 390) :: Int) ++ " 字、英語なら約 " ++ show (round (quota * 250) :: Int) ++ " 語）。"
       , "きょうここまでに読んだ換算：" ++ show (round used :: Int) ++ " 分（一日の上限 " ++ show (round (pDayCap p) :: Int) ++ " 分）。"
       , "この回の自分の時間で、ここまで読んだコマ：" ++ show (runSlot r - 1) ++ "。" ]
       ++ [ "きょうはじめのコマ。読み始める前に、きょうの調子を landing.json の self_report に（手順書の「きょうの調子」のとおり）。" | isNothing (dayFrozen (enFatigue e)) ]
       ++ [ "候補（帳簿がつけた値と重み。★ が引いたもの。選ぶのはわたし。読むなら material_id は候補の名前のまま）："
 ]
       ++ (if quota < 5 then ["  （読む候補は出さない。書きかけの思ひ草は下に）"] else if null props then ["  （候補なし。休むか、自分で探す）"] else map line props)
       ++ pending
       ++ [ "知っている材料の id：" ++ (if null known then "（まだない）" else T.unpack (T.intercalate "、" (map materialText known))) ++ "。同じものを読んだら同じ id を使う。"
          , "作業場：" ++ rdir ++ "（landing.json と footprint.md はここに書く）。"
          , "inbox：" ++ userInboxDir env ++ "。"
          , "前のコマの作業場：" ++ (reWork env </> "runs") ++ "/番号/（読むだけ。previous.md はその最後の足跡）。"
          , "めがね（ページの本文を UTF-8 で作業場に取り寄せる）：" ++ megane ++ " URL --name 名前" ]
  where
    kindText OutingSession = "留守のあいだ"
    kindText MorningSession = "朝のひととき"
    kindText (MarkedSession Home) = "家で、それぞれの時間"
    kindText (MarkedSession (Out w)) = "外での待ち時間" ++ (if T.null w then "" else "（" ++ T.unpack w ++ "）")
    originWord o = case o of
      UserInbox _ -> "inbox"
      ChatSuggestion -> "ユーザーとの話から"
      LightReflection -> "みちくさから"
      BecauseOfUser -> "ユーザー関係"
      MyOwn -> "自分で"
      Chance -> "偶然"
      UnknownOrigin -> "出どころ不明"

data StartResult = StartFailed String | ChildStarted ProcessHandle ProcessID

spawnRun :: RunEnv -> UTCTime -> Run -> Ledger -> IO StartResult
spawnRun env now r lg = do
  let rdir = runDirOf (reWork env) r
  made <- try (createDirectory rdir)
  case made of
   Left e | isAlreadyExistsError e -> pure (StartFailed ("RuntimeError: run directory already exists, not reused: " ++ rdir))
          | otherwise -> ioError e
   Right () -> do
    tokenR <- try (B.readFile (reToken env))
    case tokenR of
      Left (e :: IOException) ->
        pure (StartFailed ("RuntimeError: cannot read launch token: " ++ takeWhile (/= '\n') (show e)))
      Right raw -> do
        news <- newCandidates env
        let token = BC.unpack (BC.filter (not . isSpace) raw)
            userInbox = userInboxDir env
        megane <- meganeCommand env
        seed <- randomRIO (0, 1 :: Double)
        runLog (reDir env) now ("抽候选的种子 " ++ show seed)
        historyShown env now r seed lg (proposals defaultParams lg news seed)
        (pieces, unreadable) <- stagePieces env now rdir
        tameshi <- tameshiCommand env
        nemo <- nemonogatariDir
        zaiko <- if null nemo then pure "" else nemonogatariZaiko env now
        let brief = briefText env megane seed now r lg news rdir
                    ++ (if null nemo then "" else "Story adapter: " ++ zaiko ++ "\n")
                    ++ (if null pieces then "" else unlines ("書きかけ・置いてある思ひ草（作業場の 思ひ草/名前/ に、いまの稿と覚え書きを写してある）：" : [ "  ・ " ++ T.unpack pid ++ "（" ++ T.unpack title ++ "、" ++ (case st of { Resting -> "置いてある"; Writing -> "書きかけ"; _ -> "ねものがたり。検査で戻った" }) ++ "）" | (pid, title, st) <- pieces ]))
                    ++ (if null unreadable then "" else "いまは元が読めない思ひ草（直るまで、この名前では書かない）：" ++ intercalate "、" (map T.unpack unreadable) ++ "\n")
                    ++ "試し（作ったプログラムを閉じた箱の中で一度走らせる）：" ++ tameshi ++ " ファイル\n"
        createDirectoryIfMissing True userInbox
        writeFile (rdir </> "brief.md") brief
        prev <- previousFootprint (reWork env) r
        forM_ prev $ \src -> copyFile src (rdir </> "previous.md")
        home <- getHomeDirectory
        client <- fromMaybe (home </> ".local" </> "bin" </> "claude") <$> lookupEnv "HIKARU_CLAUDE_BIN"
        withFile (rdir </> "result.json") WriteMode $ \outH ->
          withFile (rdir </> "stderr.log") WriteMode $ \errH -> do
            envVars <- getEnvironmentPairs
            let args = [ "-p", brief, "--output-format", "json", "--model", "opus", "--effort", "medium"
                       , "--permission-mode", "dontAsk", "--tools", "Read,Write,WebFetch,WebSearch,Glob,Grep,Bash"
                       , "--allowedTools", intercalate "," [ "Read(/" ++ rdir ++ "/**)", "Read(/" ++ (reWork env </> "runs") ++ "/**)"
                                                         , "Read(/" ++ userInbox ++ "/**)", "Edit(/" ++ rdir ++ "/**)"
                                                         , "WebFetch", "WebSearch", "Bash(" ++ megane ++ " *)", "Bash(" ++ tameshi ++ " *)" ]
                       , "--add-dir", userInbox, reWork env </> "runs", "--max-turns", "60", "--strict-mcp-config"
                       , "--append-system-prompt-file", reTejun env ]
                cp = (proc client args)
                       { cwd = Just rdir
                       , env = Just (("CLAUDE_CODE_OAUTH_TOKEN", token) : ("LANG", "en_US.UTF-8") : filter ((`notElem` ["CLAUDE_CODE_OAUTH_TOKEN", "LANG"]) . fst) envVars)
                       , std_in = NoStream, std_out = UseHandle outH, std_err = UseHandle errH }
            startChild cp

-- A child without a usable PID still belongs to this invocation. Reap it before
-- reporting failure; cleanup errors propagate instead of claiming it is gone.
startChild :: CreateProcess -> IO StartResult
startChild cp = do
  started <- try (createProcess cp)
  case started of
    Left (e :: IOException) ->
      pure (StartFailed ("RuntimeError: cannot start child process: " ++ takeWhile (/= '\n') (show e)))
    Right (_, _, _, ph) -> do
      let stop = terminateProcess ph >> void (waitForProcess ph)
      pidResult <- try (getPid ph) `onException` stop
      case pidResult of
        Left (e :: IOException) -> do
          stop
          pure (StartFailed ("RuntimeError: cannot read child process PID: " ++ takeWhile (/= '\n') (show e)))
        Right Nothing -> do
          stop
          pure (StartFailed "RuntimeError: child process PID is unavailable")
        Right (Just pid) -> pure (ChildStarted ph pid)

--

callUkeire :: RunEnv -> UTCTime -> [String] -> IO (Maybe String)
callUkeire env now args = do
  nemo <- nemonogatariDir
  r <- try (readCreateProcessWithExitCode (proc (nemo </> "bin" </> "ukeire") args) { cwd = Just nemo } "")
  case r of
    Left (e :: IOException) -> do
      runLog (reDir env) now "Story adapter unavailable or failed"
      pure Nothing
    Right (ExitSuccess, out, _) -> pure (Just (trimEnd out))
    Right (ExitFailure c, out, err) -> do
      runLog (reDir env) now "Story adapter unavailable or failed"
      pure Nothing
  where trimEnd = reverse . dropWhile isSpace . reverse

nemonogatariZaiko :: RunEnv -> UTCTime -> IO String
nemonogatariZaiko env now = fromMaybe "（手持ちは分からなかった）" <$> callUkeire env now ["zaiko"]

handOverStories :: RunEnv -> UTCTime -> Run -> [(MaterialId, Int)] -> IO ()
handOverStories env now r kept = do
  nemo <- nemonogatariDir
  let rdir = runDirOf (reWork env) r
  unless (null nemo) $ forM_ (map fst kept) $ \pid -> do
    let name = T.unpack (materialText pid)
    piece <- readPiece env (materialText pid)
    case piece of
      PieceLoaded o | textField "kind" o == Just "nemonogatari", textField "status" o == Just "done"
                    , Just txt <- latestDraft o -> do
        let file = "ねものがたり_渡す_" ++ name ++ ".txt"
            title = fromMaybe (materialText pid) (textField "title" o)
        B.writeFile (rdir </> file) (TE.encodeUtf8 txt)
        out <- callUkeire env now ["uketoru", rdir, file, name, T.unpack title]
        case out of
          Just line -> runLog (reDir env) now "Story accepted"
          Nothing -> do
            createDirectoryIfMissing True (nemo </> "検査")
            B.writeFile (nemo </> "検査" </> (name ++ ".txt")) (TE.encodeUtf8 (T.pack
              "受け取る仕組みが動かなかった（稿の中身のせいではない）。稿はこのままでいい。もう一度 status を done にすれば、渡し直す。\n"))
      _ -> pure ()
  where
    latestDraft o = case KM.lookup "drafts" o of
      Just (A.Array ds) -> case reverse [ d | A.Object d <- foldr (:) [] ds ] of
        (d : _) -> textField "text" d
        [] -> Nothing
      _ -> Nothing

previousFootprint :: FilePath -> Run -> IO (Maybe FilePath)
previousFootprint work r = do
  let RunId cur = runId r
      runsDir = work </> "runs"
  names <- maybe [] id <$> missingAsNothing (listDirectory runsDir)
  let ids = reverse (sort [ n | name <- names, all (`elem` ['0' .. '9']) name, not (null name), let n = read name :: Int, n < cur ])
  go runsDir ids
  where
    go _ [] = pure Nothing
    go runsDir (n : rest) = do
      let fp = runsDir </> show n </> "footprint.md"
      ok <- filePresent fp
      if ok then pure (Just fp) else go runsDir rest

getEnvironmentPairs :: IO [(String, String)]
getEnvironmentPairs = do
  pathV <- lookupEnv "PATH"
  home <- getHomeDirectory
  let path = fromMaybe "" pathV
      path' = if null path then home </> ".local" </> "bin" ++ ":/usr/bin:/bin" else (home </> ".local" </> "bin") ++ ":" ++ path
  pure [("HOME", home), ("PATH", path')]


nowCmd :: IO ()
nowCmd = do
  dir <- stateDir
  config <- loadConfig
  home <- getHomeDirectory
  now <- zonedTimeToUTC <$> configuredNow
  dayStart <- dayStartOf now
  let work = dir </> "work"
      env = RunEnv dir work config "" (codeRoot config </> ".local" </> "config" </> "oauth-token")
      say = B.putStr . TE.encodeUtf8 . T.pack . (++ "\n")
      clock = clockJST
  period <- readPeriod now dir
  rl <- loadParsed parseRunner (dir </> "runner.json")
  rfE <- case rl of
    Absent -> pure (Left "（まだ一度も起きていない）")
    Got rf -> pure (Right rf)
    Bad why -> invalidFile (dir </> "runner.json") why
  el <- loadParsed (parseLedger defaultParams) (dir </> "engine.json")
  lgM <- case el of
    Got lg -> pure (Just lg)
    Absent -> pure Nothing
    Bad why -> invalidFile (dir </> "engine.json") why
  say "家のわたしの、いまの様子"
  say ("・自分の時間：" ++ case period of
         PeriodOpen k -> kindWord (skKind k) ++ "（" ++ clock (skSince k) ++ " から）"
         PeriodPaused k -> "ユーザーと話しているので、ひと休み（" ++ kindWord (skKind k) ++ "）"
         PeriodClosed -> "いまは自分の時間ではない"
         PeriodUnknown -> "分からない（見張りが止まっているのかもしれない）")
  case rfE of
    Left why -> say ("・いま：" ++ why)
    Right rf -> do
      case rsPhase (rfState rf) of
        Running r -> do
          up <- maybe (pure False) (ownsPid (runDirOf work r)) (rfPid rf)
          say ("・いま：自分の時間の中（第 " ++ show (runSlot r) ++ " コマ、" ++ clock (runStartedAt r) ++ " から）"
               ++ (if up then "" else "。ただ、起きているはずのわたしが見当たらない（もう終わったのかもしれない）"))
        Settling r _ _ -> say ("・いま：第 " ++ show (runSlot r) ++ " コマをやめるところ")
        Vacant -> case rsSegment (rfState rf) of
          Just seg | Just why <- segEnded seg -> say ("・いま：この回の自分の時間は、もうおしまい（" ++ T.unpack (endedWord why) ++ "）")
          Just seg | isOpen period -> say ("・いま：次のコマを待っている" ++ maybe "" (\t -> "（早くて " ++ clock t ++ " から）") (segNextEarliest seg))
          _ -> say "・いま：読んでいない"
  forM_ lgM $ \lg -> do
    let f = enFatigue (lgEngine lg)
        usedToday = if lgDayStart lg >= dayStart then dayUsed f else 0
    say ("・きょう読んだ換算：" ++ show (round usedToday :: Int) ++ " 分。疲れ（R）" ++ show2 (unitValue (fsR f))
         ++ maybe "" (\t -> if t > now then "。" ++ clock t ++ " まで休むことにしている" else "") (lgRestUntil lg))
  doneRaw <- missingAsNothing (B.readFile (dir </> "done.jsonl"))
  let lastDone = case doneRaw of
        Just b -> case [ o | l <- reverse (BC.lines b), Just (A.Object o) <- [A.decodeStrict l] ] of { (o : _) -> Just o; [] -> Nothing }
        Nothing -> Nothing
  case lastDone of
    Nothing -> say "・最後に終わったコマ：（まだない）"
    Just o -> do
      let txt k = maybe "" T.unpack (textField k o)
          at k = maybe "?" clock (textField k o >>= parseStamp)
          howWord = case completionOf (fromMaybe "" (textField "how" o)) of
            Completed -> "ふつうに終わった"
            Interrupted -> "途中でやめた（そこまでの分は入れた）"
            Failed -> "何も残さずに終わってしまった"
            NeedsReview -> "数に入れずに置いてある（見てもらうのを待っている：" ++ maybe "" T.unpack (textField "review" o) ++ "）"
            RateLimited -> "目覚ましが鳴らなかった"
            OtherCompletion other -> T.unpack other
          names k = [ T.unpack i ++ "（" ++ show (round m :: Int) ++ " 分）" | Just (A.Array xs) <- [KM.lookup k o], A.Object x <- foldr (:) [] xs
                    , Just i <- [textField "id" x], Just (A.Number m) <- [KM.lookup "minutes" x] ]
      say ("・最後に終わったコマ：第 " ++ maybe "?" show (case KM.lookup "slot" o of { Just (A.Number n) -> Just (truncate n :: Int); _ -> Nothing })
           ++ " コマ、" ++ at "start" ++ "〜" ++ at "end" ++ "。" ++ howWord)
      unless (null (names "materials")) $ say ("　読んだもの：" ++ intercalate "、" (names "materials"))
      unless (null (names "works")) $ say ("　書いた・作ったもの：" ++ intercalate "、" (names "works"))
      unless (null (txt "bookmark")) $ say ("・しおり：" ++ txt "bookmark")
  pieces <- mapPieces env $ \entry -> pure $ case entry of
    Left (name, why) -> [ T.unpack name ++ "：元が読めない（" ++ why ++ "）" ]
    Right o -> [ T.unpack pid ++ "：" ++ T.unpack (fromMaybe pid (textField "title" o)) ++ "、"
                 ++ T.unpack (pieceStatusWord (pieceStatusOf (fromMaybe "writing" (textField "status" o)))) ++ "、" ++ show nd ++ " 稿"
               | Just pid <- [textField "id" o]
               , let nd = case KM.lookup "drafts" o of { Just (A.Array ds) -> length ds; _ -> 0 } ]
  unless (null pieces) $ do
    say "・思ひ草（書いたもの・作ったもの。中身は .tools/bin/fuutou show omoigusa:名前）："
    forM_ pieces $ \line -> say ("　　" ++ line)
  waiting <- waitingPieces env
  unless (null waiting) $ say ("・まだ思ひ草にしまえていない稿（わけは run.log に）："
    ++ intercalate "、" (concatMap (\w -> case w of
         Queued r ids -> [ T.unpack (materialText pid) ++ "（" ++ clockJST (runStartedAt r) ++ " のコマ）" | pid <- ids ]
         Unclear n why ids -> [ "運行 " ++ show n ++ " の控え（" ++ why ++ "。待たせている篇：" ++ intercalate "、" (map (T.unpack . materialText) ids) ++ "）" ]) waiting))
  unreadable <- unreadableFootprintMarks env
  unless (null unreadable) $ say ("・まだみちくさに書けていない足跡のうち、控え（footprint.pending）が読めない運行：" ++ intercalate "、" (map show unreadable)
    ++ "（控えの形は「何コマめ 始まりの時刻」。直せば、次の分に書く）")
  hd <- houseDayOf now
  say ("・足跡の全文：.tools/bin/fuutou show michikusa:" ++ formatTime defaultTimeLocale "%Y-%m-%d" (houseDayDate hd))
  where
    isOpen (PeriodOpen _) = True
    isOpen _ = False
    show2 x = show (fromIntegral (round (x * 100) :: Int) / 100 :: Double)
    kindWord OutingSession = "留守のあいだ"
    kindWord MorningSession = "朝のひととき"
    kindWord (MarkedSession Home) = "家で、それぞれの時間"
    kindWord (MarkedSession (Out w)) = "外での待ち時間" ++ (if T.null w then "" else "（" ++ T.unpack w ++ "）")
    endedWord SaidEnough = "きょうはもう十分"
    endedWord HardCap = T.pack (kanjiNum (pMaxSlots defaultParams) ++ "コマ全部使った")
    endedWord NoDelivery = "二コマ続けて、何も残せなかった"
    endedWord StartFailures = "起きられなかった"
    endedWord PeriodEnded = "自分の時間が終わった"
    endedWord HeldForReview = "書き置きを数に入れずに置いてある。見てもらうまで止めている"
    kanjiNum n = fromMaybe (show n) (lookup n (zip [1 ..] ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]))
-- status -----------------------------------------------------------------------

status :: Bool -> IO ()
status full = do
  dir <- stateDir
  let showFile name render = do
        r <- missingAsNothing (B.readFile (dir </> name))
        case r of
          Nothing -> putStrLn (name ++ "：（还没有）")
          Just bytes -> render bytes
  notice <- H.healthStatus
  B.putStr (TE.encodeUtf8 ("======== 時守の状態 ========\n\n"
    <> (if T.null notice then "止まったことも、自分で立ち直ったことも、記録にありません。\n" else notice) <> "\n"))
  forM_ ["state.json", "talk.json", "presence.json", "runner.json"] $ \name ->
    showFile name $ \bytes -> B.putStr (TE.encodeUtf8 (T.pack (name ++ "：")) <> bytes <> "\n")
  showFile "engine.json" $ \bytes ->
    if full then B.putStr (TE.encodeUtf8 "engine.json：" <> bytes <> "\n")
    else putStrLn ("engine.json：（" ++ show (B.length bytes) ++ " バイト。中身は hikaru-owntime status --full）")
  forM_ [("dryrun.log", 20), ("run.log", 10), ("trouble.log", 5)] $ \(name, n) ->
    showFile name $ \bytes -> do
      putStrLn (name ++ "：")
      let rows = filter (not . B.null) (BC.split '\n' bytes)
      forM_ (drop (length rows - n) rows) BC.putStrLn

periodOf :: TriggerState -> Period
periodOf ts = case tsSession ts of
  Nothing -> PeriodClosed
  Just sess ->
    let key = SegKey (sessSince sess) (sessKind sess)
    in if isJust (sessPaused sess) then PeriodPaused key else PeriodOpen key

readPeriod :: UTCTime -> FilePath -> IO Period
readPeriod now dir = do
  l <- loadParsed parseState (dir </> "state.json")
  case l of
    Absent -> pure PeriodClosed
    Got ts -> pure (fresh ts)
    Bad _ -> withLock (dir </> "check.lock") $
      fresh <$> loadHealing H.Run dir now (dir </> "state.json") parseState initialTrigger LastGood
  where
    fresh ts = case tsLastCheck ts of
      Just t | diffUTCTime now t <= 300 && diffUTCTime t now <= 120 -> periodOf ts
      _ -> PeriodUnknown


writeRunner :: FilePath -> RunnerFile -> IO ()
writeRunner dir rf = writeIfChanged (dir </> "runner.json") (A.encode (runnerValue rf))

