
-- | Schedule activities using recent conversation and presence signals.
module Hikaru.OwnTime.Trigger
  ( Previous(..), Doko(..), Place(..), Doing(..), Situation(..), Change(..), Heard(..), Observed(..),
    Received(..), laterThan, Waiting(..), InEffect(..), Talk(..), Settled(..), Fate(..), Immediate(..),
    afterNewTalk, whileWaiting, settleWaiting, talkEnd, Inputs(..), SessionKind(..), Session(..),
    TriggerState(..), Decision(..), initialTrigger, decide, effectivePresence, effectiveWaiting, activeTalk,
    SegKey(..), Period(..), RunId(..), Run(..), Phase(..), StopWhy(..), EndReason(..), Segment(..),
    RunnerState(..), Landing(..), Observation(..), Room(..), Tick(..), Action(..), initialRunner, tick,
    nextSlot, endedWith
  ) where

import Control.Monad (guard, void)
import Data.List (sort)
import Data.Maybe (isJust, isNothing)
import Data.Text (Text)
import Data.Time (NominalDiffTime, UTCTime, addUTCTime, diffUTCTime)
import Hikaru.OwnTime.Fatigue

data Previous = Previous { prevHome :: Bool, prevFrom :: Maybe UTCTime, prevUntil :: UTCTime }
  deriving (Eq, Show)

data Doko
  = Doko
      { dokoHome   :: Bool          -- ^ いま家の Wi-Fi につながっているか
      , dokoSince  :: UTCTime       -- ^ いまの状態がいつからか
      , dokoBefore :: Maybe Previous    -- ^ ひとつ前にいた、名前のある所
      }
  | DokoUnknown                     -- ^ 知らせがない、読めない、出かけたまま一日以上古い
  deriving (Eq, Show)

data Place = Home | Out Text
  deriving (Eq, Show)

data Doing
  = WithYou   -- ^ Shared activity
  | OnMyOwn   -- ^ Independent activity
  | Asleep    -- ^ Sleep status
  deriving (Eq, Show)

data Situation = Situation { sitPlace :: Place, sitDoing :: Doing }
  deriving (Eq, Show)

data Change = Set Situation | Clear
  deriving (Eq, Show)

data Heard = Heard { heardSession :: Maybe Text, heardAt :: UTCTime }
  deriving (Eq, Show)

data Observed = Observed { obsHeard :: Heard, obsTied :: Bool }
  deriving (Eq, Show)

newtype Received = Received { recHeard :: Heard }
  deriving (Eq, Show)

laterThan :: Observed -> Received -> Bool
laterThan (Observed (Heard os ot) tied) (Received (Heard ds dt))
  | ot > dt = True
  | ot < dt = False
  | otherwise = tied || isNothing os || isNothing ds || os /= ds

data Waiting = Waiting
  { wSince  :: UTCTime     -- ^ 記した時刻
  , wBasis  :: Received   -- ^ 受けた一言
  , wChange :: Change
  } deriving (Eq, Show)

data InEffect = InEffect
  { eSince     :: UTCTime     -- ^ 記した時刻
  , eBasis     :: Received   -- ^ 受けた一言
  , eCommitted :: UTCTime     -- ^ 効いた時刻（見張りが確かめた時刻）
  , eSituation :: Situation
  } deriving (Eq, Show)

data Talk = Talk
  { talkFirst     :: UTCTime         -- ^ この層が最初に立った時刻（締め切りの起点）
  , talkSince     :: UTCTime         -- ^ 最近に記した時刻（終わりを計る起点）
  , talkCancelled :: Maybe UTCTime   -- ^ より後に記した一筆が効いて、取り消された時刻
  , talkPrevEnd   :: Maybe UTCTime   -- ^ この層が取って代わった前の層が終わった時刻（見張りがまだ見ていなかった分を、あとから正しく判断するため）
  } deriving (Eq, Show)

data Settled
  = TooSoon                       -- ^ まだ一分たっていない
  | Dropped                      -- ^ 受けた一言のあとに記録される一言があったので、効かせない
  | Applied (Maybe InEffect)     -- ^ 効いた（消す一筆なら Nothing）
  deriving (Eq, Show)

data Fate = Survives | DroppedByTalk
  deriving (Eq, Show)

data Immediate = EndsNow | NoEffect
  deriving (Eq, Show)

afterNewTalk :: Change -> Fate
afterNewTalk Clear = DroppedByTalk
afterNewTalk (Set (Situation _ doing)) = case doing of
  OnMyOwn -> DroppedByTalk
  Asleep -> DroppedByTalk
  WithYou -> Survives

whileWaiting :: Change -> Immediate
whileWaiting Clear = NoEffect
whileWaiting (Set (Situation _ doing)) = case doing of
  WithYou -> EndsNow
  Asleep -> EndsNow
  OnMyOwn -> NoEffect

settleWaiting :: Params -> UTCTime -> Maybe Observed -> Waiting -> Settled
settleWaiting p now lastTalk w
  | now < addUTCTime (minutesOf (pMarkSettle p)) (wSince w) = TooSoon
  | afterNewTalk (wChange w) == DroppedByTalk && maybe False (`laterThan` wBasis w) lastTalk = Dropped
  | otherwise = Applied $ case wChange w of
      Set s -> Just (InEffect (wSince w) (wBasis w) now s)
      Clear -> Nothing

talkEnd :: Params -> Talk -> [UTCTime] -> UTCTime
talkEnd p t msgs = maybe expiry (min expiry) (talkCancelled t)
  where
    tl = minutesOf (pConvTail p)
    expiry = go (addUTCTime tl (talkSince t)) (sort [m | m <- msgs, m > talkSince t])
    go e [] = e
    go e (m : ms)
      | m < e = go (addUTCTime tl m) ms
      | otherwise = e

data Inputs = Inputs
  { inNow       :: UTCTime
  , inDayStart  :: UTCTime           -- ^ この HouseDay の始まり（日本時間の 5:00）
  , inDoko      :: Doko
  , inLastTalk  :: Maybe Observed    -- ^ 見た最後の記録される一言
  , inTalkTimes :: [UTCTime]         -- ^ 直近の記録される一言の時刻（層の終わりを順に見分けるため。順は問わない）
  , inPresence  :: Maybe InEffect    -- ^ 効いている一筆（いまも効いているかどうかは、ここで決める）
  , inWaiting   :: Maybe Waiting     -- ^ 待っている一筆
  , inTalk      :: Maybe Talk        -- ^ 話に向き合う層（終わっているかどうかは、ここで決める）
  }
  deriving (Show)

data SessionKind
  = OutingSession          -- ^ Away-state trigger
  | MorningSession         -- ^ Morning window
  | MarkedSession Place    -- ^ Explicit activity at a given place
  deriving (Eq, Show)

data Session = Session
  { sessKind    :: SessionKind
  , sessSince   :: UTCTime
  , sessPaused  :: Maybe UTCTime  -- ^ 一時停止しているなら、その起点（層が最初に立った時刻と、始まりの遅いほう）。再開するまで動かない
  , sessWasAway :: Bool           -- ^ このあいだにユーザーが10 分以上家を出ていたか（帰ってきたら終わる）
  }
  deriving (Eq, Show)

data TriggerState = TriggerState
  { tsDayStart    :: Maybe UTCTime  -- ^ いまの HouseDay の始まり
  , tsStarts      :: Int            -- ^ この HouseDay に始めた回数（決まりでは見ない。状態に書いて、見るだけ）
  , tsMorningUsed :: Bool           -- ^ Morning window already used this HouseDay
  , tsOutingOf    :: Maybe UTCTime  -- ^ 自分の時間をもう始めた外出（家を出た時刻）
  , tsLeftToday   :: Bool           -- ^ この HouseDay に、ユーザーが10 分以上家にいなかったことがあるか
  , tsAway        :: Maybe UTCTime  -- ^ いまの外出の、家を出た時刻（分からなければ、分かる中でいちばん遅い目安）
  , tsBackAt      :: Maybe UTCTime  -- ^ 最後に、10 分以上の外出から帰ってきた時刻
  , tsLastCheck   :: Maybe UTCTime  -- ^ 前に見た時刻
  , tsMarkUsed    :: Maybe UTCTime  -- ^ もう自分の時間を始めたり再開したりするのに使った一筆（記した時刻）
  , tsSession     :: Maybe Session
  }
  deriving (Eq, Show)

data Decision
  = DidStart SessionKind
  | DidPause
  | DidResume String  -- ^ 再開したわけ
  | DidEnd String     -- ^ 終わったわけ
  deriving (Eq, Show)

initialTrigger :: TriggerState
initialTrigger = TriggerState Nothing 0 False Nothing False Nothing Nothing Nothing Nothing Nothing

minutesOf :: Double -> NominalDiffTime
minutesOf m = realToFrac (m * 60)

outside :: Place -> Bool
outside (Out _) = True
outside Home = False

sessionPlace :: SessionKind -> Place
sessionPlace (MarkedSession place) = place
sessionPlace OutingSession = Home
sessionPlace MorningSession = Home

homeNow :: Inputs -> Bool
homeNow inp = case inDoko inp of
  Doko True _ _ -> True
  Doko False _ _ -> False
  DokoUnknown -> False   -- Unknown presence cannot trigger a home session.

realOut :: Params -> Inputs -> TriggerState -> Bool
realOut p inp st = case inDoko inp of
  Doko False _ _ -> maybe False (\t -> diffUTCTime (inNow inp) t >= minutesOf (pAwayMin p)) (tsAway st)
  Doko True _ _ -> False
  DokoUnknown -> False   -- 分からないときは「出かけている」とも言わない（出かけたことでは始めない）。外の一筆が効くかは 'validSituation' が、見張りの覚えている外出で別に決める

validSituation :: Params -> Inputs -> TriggerState -> UTCTime -> Situation -> Maybe ()
validSituation p inp st t (Situation place _)
  | outside place = do
      guard out
      guard (t >= inDayStart inp || maybe True (<= inDayStart inp) (tsAway st))
  | otherwise = do
      guard (t >= inDayStart inp)
      guard (not (out && maybe False (t <) (tsAway st)))
  where out = case inDoko inp of
          DokoUnknown -> maybe False (\a -> diffUTCTime (inNow inp) a >= minutesOf (pAwayMin p)) (tsAway st)
          Doko True _ _ -> False
          Doko False _ _ -> realOut p inp st

effectivePresence :: Params -> Inputs -> TriggerState -> Maybe InEffect
effectivePresence p inp st = do
  e <- inPresence inp
  let t = eSince e
      s = eSituation e
  guard (t <= inNow inp)
  guard (maybe True (t >=) (tsBackAt st))
  guard (not (sitDoing s == Asleep && maybe False (`laterThan` eBasis e) (inLastTalk inp)))
  validSituation p inp st t s
  pure e

effectiveWaiting :: Params -> Inputs -> TriggerState -> Maybe Waiting
effectiveWaiting p inp st = do
  w <- inWaiting inp
  let t = wSince w
  guard (t <= inNow inp)
  guard (maybe True (t >=) (tsBackAt st))
  case wChange w of
    Set s -> void (validSituation p inp st t s)
    Clear -> pure ()
  guard (not (afterNewTalk (wChange w) == DroppedByTalk && maybe False (`laterThan` wBasis w) (inLastTalk inp)))
  pure w

activeTalk :: Params -> Inputs -> TriggerState -> Maybe Talk
activeTalk p inp st = do
  t <- inTalk inp
  guard (talkSince t <= inNow inp)
  guard (talkFirst t >= inDayStart inp)
  guard (maybe True (talkFirst t >=) (tsBackAt st))
  guard (inNow inp < talkEnd p t (inTalkTimes inp))
  pure t

decide :: Params -> Inputs -> TriggerState -> (TriggerState, [Decision])
decide p inp st0 =
  let (st1, rolled) = rollover st0
      (st2, moved) = observePlace st1
      pres = effectivePresence p inp st2
      wait = effectiveWaiting p inp st2
      talk = activeTalk p inp st2
      (st3, rest) = maybe (idle st2 pres wait talk) (running st2 pres wait talk) (tsSession st2)
  in (st3 { tsLastCheck = Just now }, rolled ++ moved ++ rest)
  where
    now = inNow inp
    dayStart = inDayStart inp
    since t = diffUTCTime now t
    after m t = addUTCTime (minutesOf m) t
    out = realOut p inp
    long a b = diffUTCTime b a >= minutesOf (pAwayMin p)
    lastAt = heardAt . obsHeard <$> inLastTalk inp
    freshMark st e = eCommitted e <= now
      && not (maybe False (`laterThan` eBasis e) (inLastTalk inp)) && tsMarkUsed st /= Just (eSince e)
    blocksDefault e = outside (sitPlace (eSituation e)) || sitDoing (eSituation e) /= OnMyOwn
    endReason doing = if doing == Asleep then "睡了" else "一起做点事"

    rollover st
      | tsDayStart st == Just dayStart = (st, [])
      | otherwise =
          ( st { tsDayStart = Just dayStart, tsStarts = 0, tsMorningUsed = False, tsLeftToday = False, tsSession = Nothing }
          , maybe [] (const [DidEnd "换日"]) (tsSession st) )

    observePlace st = case inDoko inp of
      DokoUnknown -> (st, [])
      Doko True back before ->
        let outings = case (tsAway st, before) of
              (Just t0, Just (Previous True (Just r) u)) | t0 <= r, r <= u -> [(t0, r), (u, back)]
              (Just t0, Just (Previous True Nothing u)) | u > t0 -> [(u, back)]
              (Just t0, _) -> [(t0, back)]
              (Nothing, Just (Previous True _ u)) -> [(u, back)]
              (Nothing, Just (Previous False f u)) -> [(maybe u id f, back)]
              (Nothing, Nothing) -> []
            returns = [b | (a, b) <- outings, long a b]
            st' = st { tsAway = Nothing
                     , tsBackAt = foldr (\b acc -> max acc (Just b)) (tsBackAt st) returns
                     , tsLeftToday = tsLeftToday st || any (> dayStart) returns }
            ends = case tsSession st of
              Just s -> sessWasAway s || any (> sessSince s) returns
              Nothing -> False
        in if ends then (st' { tsSession = Nothing }, [DidEnd "回家"]) else (st', [])
      Doko False here before ->
        let (left, oldOuting, unsure, cameBack) = case (before, tsAway st) of
              (Just (Previous True r u), Just t0)
                | u > t0 -> case r of
                    Just r' | t0 <= r', r' <= u -> (u, Just (t0, r'), False, False)  -- 記していた外出は r' に帰っていた
                    Nothing -> (u, Nothing, False, True)
                    _ -> (u, Nothing, True, False)                                     -- 順序が合わない：証拠不足
              (_, Just t0) -> (t0, Nothing, False, False)
              (Just (Previous True _ u), Nothing) -> (u, Nothing, False, False)
              (Just (Previous False f u), Nothing) -> (maybe u id f, Nothing, False, False)
              (Nothing, Nothing) -> (here, Nothing, False, False)
            backFromOld = case oldOuting of
              Just (a, r) | long a r -> Just r
              _ -> Nothing
            stA = st { tsAway = Just left
                     , tsBackAt = maybe (tsBackAt st) (\r -> max (tsBackAt st) (Just r)) backFromOld
                     , tsLeftToday = tsLeftToday st || maybe False (> dayStart) backFromOld
                     , tsOutingOf = if unsure then Just left else tsOutingOf st }
            (stB, ended) = case (tsSession stA, backFromOld) of
              (Just s, Just r) | sessWasAway s || r > sessSince s ->
                (stA { tsSession = Nothing }, [DidEnd "中间回来过"])
              (Just _, Nothing) | cameBack ->
                (stA { tsSession = Nothing }, [DidEnd "中间回来过，时间不详"])
              _ -> (stA, [])
            stC | long left now =
                    stB { tsLeftToday = True
                        , tsSession = fmap (\s -> s { sessWasAway = True }) (tsSession stB)
                        , tsOutingOf = maybe (tsOutingOf stB) (const (Just left)) (tsSession stB) }
                | otherwise = stB
        in (stC, ended)

    running st pres wait talk s = case (wait, pres) of
      (Just w, _)
        | Set sit <- wChange w, whileWaiting (wChange w) == EndsNow -> finish (endReason (sitDoing sit))
      (_, Just e)
        | sitDoing (eSituation e) == WithYou -> finish "一起做点事"
        | sitDoing (eSituation e) == Asleep -> finish "睡了"
        | outside (sitPlace (eSituation e)) /= outside (sessionPlace (sessKind s)) -> finish "换地方了"
      _ -> pauseOrGo st pres wait talk s
      where finish why = (st { tsSession = Nothing }, [DidEnd why])

    pauseOrGo st pres wait talk s = case sessPaused s of
      Nothing -> case talk of
        Just t -> (st { tsSession = Just s { sessPaused = Just (max (talkFirst t) (sessSince s)) } }, [DidPause])
        Nothing -> (st, [])
      Just pausedAt ->
        let deadline = after (pPauseMax p) pausedAt
            held = isJust wait
            goOn = st { tsSession = Just s { sessPaused = Nothing } }
            layerEnd = case inTalk inp of
              Nothing -> pausedAt
              Just t | talkFirst t > pausedAt -> maybe (talkFirst t) (min (talkFirst t)) (talkPrevEnd t)
                     | otherwise -> talkEnd p t (inTalkTimes inp)
            cancelled = maybe False (\t -> maybe False (<= layerEnd) (talkCancelled t)) (inTalk inp)
            resumeWhy = if cancelled then "专心说话取消了" else "专心说话结束了"
            byMark = case pres of
              Just e | not held, isNothing talk, sitDoing (eSituation e) == OnMyOwn, freshMark st e
                     , eCommitted e <= deadline -> Just e
              _ -> Nothing
            newLayer = case inTalk inp of
              Just t | talkFirst t > pausedAt, isJust talk -> Just t
              _ -> Nothing
            tooLong = "暂停满 30 分钟，还在说话"
        in case byMark of
             Just e -> (goOn { tsMarkUsed = Just (eSince e) }, [DidResume "又各忙各的了"])
             Nothing
               | Just t <- newLayer, not held, layerEnd <= deadline ->
                   let deadline' = after (pPauseMax p) (talkFirst t)
                   in if now >= deadline'
                        then (st { tsSession = Nothing }, [DidResume resumeWhy, DidPause, DidEnd tooLong])
                        else (st { tsSession = Just s { sessPaused = Just (talkFirst t) } }, [DidResume resumeWhy, DidPause])
               | isNothing talk, not held, layerEnd <= deadline, layerEnd <= now -> (goOn, [DidResume resumeWhy])
               | now >= deadline -> (st { tsSession = Nothing }, [DidEnd tooLong])
               | otherwise -> (st, [])

    idle st pres wait talk
      | isJust wait || isJust talk = (st, [])
      | Just e <- pres, sitDoing (eSituation e) == OnMyOwn, freshMark st e =
          begin st (MarkedSession (sitPlace (eSituation e))) (\x -> x { tsMarkUsed = Just (eSince e) })
      | maybe False blocksDefault pres = (st, [])
      | homeNow inp, not (tsMorningUsed st), not (tsLeftToday st), Just l <- lastAt
      , l < dayStart, now >= dayStart, since l >= minutesOf (pConvTail p + pNightCap p) =
          begin st MorningSession (\x -> x { tsMorningUsed = True })
      | Just left <- tsAway st, out st, tsOutingOf st /= Just left, since left >= minutesOf (pOutingBuffer p) =
          begin st OutingSession (\x -> x { tsOutingOf = Just left })
      | otherwise = (st, [])

    begin st kind f =
      ( f st { tsStarts = tsStarts st + 1, tsSession = Just (Session kind now Nothing (out st))
             , tsOutingOf = if out st then tsAway st else tsOutingOf st }
      , [DidStart kind] )


--
--
--
--
data SegKey = SegKey { skSince :: UTCTime, skKind :: SessionKind }
  deriving (Eq, Show)

data Period
  = PeriodOpen SegKey
  | PeriodPaused SegKey
  | PeriodClosed
  | PeriodUnknown      -- ^ 見張りの許可が分からない（読めない、古い）。走っているものは止めるが、段は終えない（Codex の審査 A4）
  deriving (Eq, Show)

newtype RunId = RunId Int
  deriving (Eq, Ord, Show)

data Run = Run
  { runId        :: RunId
  , runSeg       :: SegKey
  , runSlot      :: Int       -- ^ この段の何コマめか（1 から。消えてやり直すときは同じ番号）
  , runStartedAt :: UTCTime
  }
  deriving (Eq, Show)

data Phase
  = Vacant            -- ^ 走っているものはない
  | Running Run     -- ^ 走っている
  | Settling Run StopWhy UTCTime  -- ^ 止めるよう伝えた（わけと、伝えた時刻）。収まったのを見るまで、次を起こさない
  deriving (Eq, Show)

data StopWhy = TimedOut | Asked
  deriving (Eq, Show)

data EndReason
  = SaidEnough          -- ^ そのときのわたしが「今日はもう十分」と言った
  | HardCap         -- ^ 一段のコマ数の上限
  | NoDelivery      -- ^ 続けて二コマ、何も交付がなかった
  | StartFailures   -- ^ 起動の失敗が尽きた
  | PeriodEnded     -- ^ 見張りが時段を閉じた
  | HeldForReview   -- ^ 書き置きを数に入れずに置いた（見てもらう）
  deriving (Eq, Show)

data Segment = Segment
  { segKey          :: SegKey
  , segSlots        :: Int               -- ^ 落ち着いたコマの数
  , segFailures     :: Int               -- ^ 起動できなかった・結果を残さずに消えた回数
  , segNoDelivery   :: Int               -- ^ 続けて交付のなかったコマの数
  , segNextEarliest :: Maybe UTCTime     -- ^ 次のコマを起こしてよい最早の時刻
  , segEnded        :: Maybe EndReason
  }
  deriving (Eq, Show)

data RunnerState = RunnerState
  { rsPhase     :: Phase
  , rsSegment   :: Maybe Segment   -- ^ いまの段（終わったあとも、鍵が替わるまで覚えておく）
  , rsNextRunId :: Int
  }
  deriving (Eq, Show)

data Landing = Landing
  { landDelivered    :: Bool             -- ^ 何か交付があったか（本文を読んだ、書いた、作った）
  , landEnough       :: Bool             -- ^ 「今日はもう十分」
  , landNextEarliest :: Maybe UTCTime    -- ^ 運行の側から見た、次を起こしてよい最早の時刻（休みを選んだ、など）
  , landHeld         :: Bool             -- ^ 書き置きを数に入れずに置いて、見てもらう（読めない項目、混ざったコマ）。この段は止める
  }
  deriving (Eq, Show)

data Observation
  = NotRunning              -- ^ 走っているものはない
  | StillRunning            -- ^ いまの運行がまだ生きている
  | Arrived RunId Landing    -- ^ 結果が届いた（どの運行のものか）
  | Vanished                -- ^ いまの運行が結果を残さずに消えた（起動できなかったのも同じ）
  | Throttled (Maybe UTCTime)  -- ^ 订阅の窓が尽きて起きられなかった（失敗ではない。戻る時刻が分かればそれまで、分からなければ一時間待つ）
  deriving (Eq, Show)

data Room = HasRoom | NoRoom
  deriving (Eq, Show)

data Tick = Tick
  { tNow      :: UTCTime
  , tPeriod   :: Period
  , tObserved :: Observation
  , tRoom     :: Room
  }
  deriving (Show)

data Action
  = Launch Run      -- ^ この運行を起こす
  | AskStop Run     -- ^ この運行に止まるよう伝える
  | ForceStop Run   -- ^ 伝えても収まらない運行を止める（SIGKILL）。コマの長さ + 猶予 + 5 分を過ぎても生きているとき
  deriving (Eq, Show)

initialRunner :: RunnerState
initialRunner = RunnerState Vacant Nothing 1

nextSlot :: Segment -> Int
nextSlot seg = segSlots seg + 1

endedWith :: EndReason -> Segment -> Segment
endedWith why seg = seg { segEnded = Just why }


tick :: Params -> Tick -> RunnerState -> (RunnerState, [Action], [String])
tick p t s0 =
  let (s1, acts1, notes1) = observe p t s0
      (s2, acts2, notes2) = align p t s1
      (s3, acts3, notes3) = launch p t s2
  in (s3, acts1 ++ acts2 ++ acts3, notes1 ++ notes2 ++ notes3)


observe :: Params -> Tick -> RunnerState -> (RunnerState, [Action], [String])
observe p t s = case (rsPhase s, tObserved t) of
  (Vacant, Arrived _ _) -> (s, [], ["迟到的旧结果，忽略"])
  (Vacant, _) -> (s, [], [])

  (Running r, Arrived rid land)
    | rid == runId r -> land_ r land
    | otherwise -> (s, [], ["迟到的旧结果（" ++ showRun r ++ " 还在跑），忽略"])
  (Settling r _ _, Arrived rid land)
    | rid == runId r -> land_ r land
    | otherwise -> (s, [], ["迟到的旧结果，忽略"])

  (Running r, StillRunning)
    | overdue r -> (s { rsPhase = Settling r TimedOut now }, [AskStop r], [showRun r ++ " 超过一格还没收，请它停"])
    | otherwise -> (s, [], [])
  (Settling r _ askedAt, StillRunning)
    | diffUTCTime now askedAt > minutesOf 5 -> (s, [ForceStop r], [showRun r ++ " 请停五分钟了还是不收，强行停"])
    | otherwise -> (s, [], [])

  (Running r, Vanished) -> vanished r
  (Running r, NotRunning) -> vanished r
  (Settling r why _, Vanished) -> settled r why
  (Settling r why _, NotRunning) -> settled r why
  (Running r, Throttled resumeAt) -> throttled r resumeAt
  (Settling r _ _, Throttled resumeAt) -> throttled r resumeAt
  where
    now = tNow t
    overdue r = diffUTCTime now (runStartedAt r) > minutesOf (pGridL p + pRunGrace p)

    land_ r land = case rsSegment s of
      Just seg | segKey seg == runSeg r && segEnded seg == Nothing ->
        let seg1 = seg { segSlots = segSlots seg + 1
                       , segNoDelivery = if landDelivered land then 0 else segNoDelivery seg + 1
                       , segNextEarliest = Just (maxTime (addUTCTime (minutesOf (pGridL p)) (runStartedAt r)) (landNextEarliest land)) }
            (seg2, why)
              | landHeld land = (endedWith HeldForReview seg1, Just "落点待核对")
              | landEnough land = (endedWith SaidEnough seg1, Just "今天够了")
              | segNoDelivery seg1 >= pNoDeliveryLimit p = (endedWith NoDelivery seg1, Just "连着两格没有交付")
              | segSlots seg1 >= pMaxSlots p = (endedWith HardCap seg1, Just "到了一段的上限")
              | otherwise = (seg1, Nothing)
            note = showRun r ++ (if landDelivered land then " 收了，有交付" else " 收了，没有交付")
        in (s { rsPhase = Vacant, rsSegment = Just seg2 }, [], note : maybe [] (\w -> ["这一段结束：" ++ w]) why)
      _ -> (s { rsPhase = Vacant }, [], [showRun r ++ " 收了，但它属于别的段，不计"])

    vanished r = case rsSegment s of
      Just seg | segKey seg == runSeg r && segEnded seg == Nothing ->
        let seg1 = seg { segFailures = segFailures seg + 1
                       , segNextEarliest = Just (addUTCTime (minutesOf (pGridL p)) now) }
            seg2 = if segFailures seg1 >= pMaxFailures p then endedWith StartFailures seg1 else seg1
            notes = (showRun r ++ " 没有留下结果就没了（第 " ++ show (segFailures seg1) ++ " 次）")
                    : [ "这一段结束：起动失败用尽" | segFailures seg1 >= pMaxFailures p ]
        in (s { rsPhase = Vacant, rsSegment = Just seg2 }, [], notes)
      _ -> (s { rsPhase = Vacant }, [], [showRun r ++ " 没了（别的段）"])

    throttled r resumeAt =
      let resume = maxTime (addUTCTime (minutesOf 60) now) resumeAt
          seg' = fmap (\seg -> if segKey seg == runSeg r then seg { segNextEarliest = Just (maxTime resume (segNextEarliest seg)) } else seg) (rsSegment s)
      in (s { rsPhase = Vacant, rsSegment = seg' }, [], [showRun r ++ " 起不来：订阅的窗口到了上限，等到 " ++ show resume ++ " 再说（不算失败）"])

    settled r why
      | why == TimedOut = vanished r
      | otherwise = case rsSegment s of
        Just seg | segKey seg == runSeg r ->
          let seg1 = seg { segNextEarliest = Just (maxTime (addUTCTime (minutesOf (pGridL p)) (runStartedAt r)) (segNextEarliest seg)) }
          in (s { rsPhase = Vacant, rsSegment = Just seg1 }, [], [showRun r ++ " 收住了"])
        _ -> (s { rsPhase = Vacant }, [], [showRun r ++ " 收住了"])

maxTime :: UTCTime -> Maybe UTCTime -> UTCTime
maxTime a Nothing = a
maxTime a (Just b) = max a b


align :: Params -> Tick -> RunnerState -> (RunnerState, [Action], [String])
align _ t s = case tPeriod t of
  PeriodClosed ->
    let (s1, acts, notes) = stopIfRunning "时段关了" s
        (seg', n2) = case rsSegment s1 of
          Just seg | segEnded seg == Nothing -> (Just (endedWith PeriodEnded seg), ["这一段结束：时段关了"])
          other -> (other, [])
    in (s1 { rsSegment = seg' }, acts, notes ++ n2)
  PeriodPaused key ->
    let (s1, acts, notes) = stopIfRunning "暂停了" s
    in (adopt key s1, acts, notes)
  PeriodUnknown -> stopIfRunning "见张り的许可不明" s
  PeriodOpen key ->
    case rsPhase s of
      Running r | runSeg r /= key ->
        let (s1, acts, notes) = stopIfRunning "换了一段" s in (adopt key s1, acts, notes)
      _ -> (adopt key s, [], [])
  where
    stopIfRunning why st = case rsPhase st of
      Running r -> (st { rsPhase = Settling r Asked (tNow t) }, [AskStop r], [why ++ "，请 " ++ showRun r ++ " 停"])
      _ -> (st, [], [])
    adopt key st = case rsSegment st of
      Just seg | segKey seg == key -> st
      _ -> st { rsSegment = Just (Segment key 0 0 0 Nothing Nothing) }


launch :: Params -> Tick -> RunnerState -> (RunnerState, [Action], [String])
launch _ t s = case (tPeriod t, rsPhase s, rsSegment s, tRoom t) of
  (PeriodOpen key, Vacant, Just seg, HasRoom)
    | segKey seg == key, segEnded seg == Nothing, ready seg ->
        let r = Run (RunId (rsNextRunId s)) key (nextSlot seg) (tNow t)
        in (s { rsPhase = Running r, rsNextRunId = rsNextRunId s + 1 }, [Launch r], ["起 " ++ showRun r])
  _ -> (s, [], [])
  where
    ready seg = maybe True (<= tNow t) (segNextEarliest seg)

showRun :: Run -> String
showRun r = let RunId n = runId r in "运行 #" ++ show n ++ "（第 " ++ show (runSlot r) ++ " 格）"
