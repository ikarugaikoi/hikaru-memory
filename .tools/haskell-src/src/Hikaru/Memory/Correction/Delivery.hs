-- | 自分から届ける側（時間線の一行、出どころの索引、当時の会話の読み戻し）が、
-- ある発話に添える直しを決めるところ。手で探す側（omoide）は 'chunkNotes' だけを
-- 使い、ここを通らない。こちらのほうが厳しいのは、頼まれていないのに届けるから。
--
-- どの種類の記録から届けるか（いまは原文だけ）は、呼ぶ側が決めて、それだけを聞いてくる。
-- 外した日にかかるかどうかも、ここでは決めない。確かめる日付を、確かめる順に
-- 返すだけで、呼ぶ側がそれを全部通してから、注を使う。
module Hikaru.Memory.Correction.Delivery
  ( Reason(..), reasonCode, Flags(..), flags
  , Early(..), End(..), Verdict(..), Prepared, early, prepare, decide, noteLimit
  ) where

import Data.List (intercalate, isInfixOf, isPrefixOf, nub, sort)
import Data.Maybe (fromMaybe)
import qualified Data.Set as S
import Hikaru.Memory.Text (nfc)
import Hikaru.Memory.Correction.Annotate (Frame, chunkNotes, hits)
import Hikaru.Memory.Correction.Check (checkIndex)
import Hikaru.Memory.Correction.Parse (chain, tip)
import Hikaru.Memory.Correction.Types

-- | 届けないわけ。境を越えるのは、この決まった名前だけ。
data Reason = InvalidRevision | UnresolvedTrace | AmbiguousRevision | RevisionTooLong
  deriving (Eq, Show, Enum, Bounded)

reasonCode :: Reason -> String
reasonCode InvalidRevision = "invalid_revision"
reasonCode UnresolvedTrace = "unresolved_trace"
reasonCode AmbiguousRevision = "ambiguous_revision"
reasonCode RevisionTooLong = "revision_too_long"

-- | 注は途中で切らない。字（符号点）の数で、範囲の行と改行も数える。
noteLimit :: Int
noteLimit = 320

data Flags = Flags
  { uncertain :: S.Set EntryKey   -- ^ 読むときに形のおかしいところがあった項目
  , unanchored :: S.Set EntryKey  -- ^ 原文の発話を指す手がかりが、鎖のどこにもない項目
  , branches :: S.Set String      -- ^ 二つ以上の直しが「前の直し」にしている番号
  } deriving (Eq, Show)

-- | 夕顔ぜんたいの見立て。項目が一つもない、止める点がある、のどちらかなら届けない。
-- 知らせるだけの点（'problemStop' でないもの）は、ここでは止めない。
flags :: Yuugao -> Either CorrectionError (Either Reason Flags)
flags doc
  | null (indexEntries doc) = Right (Left InvalidRevision)
  | otherwise = do
      (problems,_) <- checkIndex doc Nothing
      pure $ if any problemStop problems then Left InvalidRevision else Right Flags
        { uncertain = S.fromList (map problemEntry (indexProblems doc))
        , unanchored = S.fromList [revisionEntry r | r <- indexRevisions doc, null (previous r), not (anchored r)]
        , branches = S.fromList [p | p <- nub linked, length (filter (==p) linked) > 1] }
  where
    previous = fromMaybe "" . revisionPrev
    linked = [p | r <- indexRevisions doc, let p = previous r, not (null p)]
    -- あとの直しは、鎖の前のほうにあるよりどころを、そのまま使える。
    anchored r = or [ "tm:" `isPrefixOf` traceName tr && traceValidName tr && not (null (traceClue tr))
                    | part <- chain doc r, tr <- revisionTraces part ]

data End
  = Stop Reason
  | Deliver String [String]   -- ^ 注（無ければ空）と、効いている直しの番号（並べた順）
  | Fail CorrectionError
  deriving (Eq, Show)

-- | 確かめる日付の組（この順に、組の中もこの順に）と、それを全部通ったあとの結果。
data Verdict = Verdict [[String]] End deriving (Eq, Show)

data Early = Decided End | NeedsRecord deriving (Eq, Show)

affected :: Yuugao -> [String] -> S.Set EntryKey
affected doc things = S.fromList [entryNo e | e <- indexEntries doc, entryName e `elem` things]

pairsFor :: Yuugao -> String -> [(Revision,Trace)]
pairsFor doc name = [(r,tr) | r <- indexRevisions doc, tr <- revisionTraces r, normName (traceName tr) == name]

-- | 記録を読まなくても決まるところまで。name は記録の名前、things は関わる項目の名前。
early :: Yuugao -> Flags -> String -> [String] -> Early
early doc fl name things
  | not (S.null (S.intersection here (uncertain fl))) = Decided (Stop InvalidRevision)
  | not (S.null (S.intersection here (unanchored fl))) = Decided (Stop UnresolvedTrace)
  | null (pairsFor doc name) = Decided (Deliver "" [])
  | otherwise = NeedsRecord
  where here = affected doc things

-- | 一つの記録について、どの断片を聞かれても同じになるところ：その記録を指す手がかりが
-- 当たる行と、断片ごとの注。同じ夕顔と同じ記録なら、一度作って使い回してよい。
data Prepared = Prepared [(Revision,Trace,[Int])] (Either CorrectionError [(Int,[String])])

-- | frames は、その記録の見える断片を空行でつないだものを歩いたもの
-- （隠した断片は、空のまま場所を残してある）。
prepare :: Yuugao -> String -> [Frame] -> [String] -> Prepared
prepare doc name frames chunks =
  Prepared [(r,tr,fst (hits tr frames name)) | (r,tr) <- pairsFor doc name] (chunkNotes doc name chunks True)

-- | 'early' が 'NeedsRecord' を返したあとに。
-- 断片の番号が負なら、後ろから数える（呼ぶ側がそう引いてきたので）。そのとき注は付かない。
decide :: Yuugao -> Flags -> [String] -> Prepared -> [String] -> Int -> Verdict
decide doc fl things (Prepared located noted) chunks i = pairs [] [] located
  where
    here = affected doc things
    at = if i < 0 then length chunks + i else i
    breaks = length . filter (=='\n')
    chunk = chunks !! at
    begin = sum [breaks c + 2 | c <- take at chunks]
    end = begin + breaks chunk + 1
    done days = Verdict (reverse days)
    pairs days matched [] = done days (finish matched)
    pairs days matched ((r,tr,found):rest)
      | null (traceClue tr) || length found /= 1 =
          if local || S.member entry here || nfc (traceClue tr) `isInfixOf` nfc chunk
            then done days (Stop UnresolvedTrace) else pairs days matched rest
      | not local = pairs days matched rest
      | S.member entry (uncertain fl) || S.member entry (unanchored fl) = done days (Stop InvalidRevision)
      | otherwise = case parts days (chain doc newest) of
          Left seen -> done seen (Stop AmbiguousRevision)
          Right seen -> pairs seen (remember (revisionId newest) newest matched) rest
      where
        local = any (\line -> begin <= line && line < end) found
        entry = revisionEntry r
        newest = tip doc r
    -- 鎖の一つずつ：枝分かれを見て、それから、その直しの番号とよりどころの日付を確かめに出す。
    parts days [] = Right days
    parts days (p:more)
      | S.member (revisionId p) (branches fl) = Left days
      | otherwise = parts (nub (take 10 (revisionId p) : ymdAll (value Evidence p)) : days) more
    remember key rev matched
      | any ((==key) . fst) matched = [(k,if k==key then rev else old) | (k,old) <- matched]
      | otherwise = matched ++ [(key,rev)]
    finish matched = case noted of
      Left err -> Fail err
      Right every ->
        let notes = if i < 0 then [] else fromMaybe [] (lookup i every)
        in if null matched /= null notes then Stop UnresolvedTrace
           else if null notes then Deliver "" []
           else scopes (map fst matched) notes matched
    -- 効いている直しごとに、その番号の注があることを確かめて、範囲を足す。
    scopes keys notes [] =
      let note = intercalate "\n" notes
      in if length note > noteLimit then Stop RevisionTooLong else Deliver note (sort keys)
    scopes keys notes ((key,rev):rest)
      | not (any (("〔直 " ++ key ++ "〕") `isInfixOf`) notes) = Stop UnresolvedTrace
      | not (null scope) = scopes keys (notes ++ ["〔直 " ++ key ++ "〕の範囲：" ++ scope]) rest
      | revisionKind rev == Just Misread = Stop UnresolvedTrace
      | otherwise = scopes keys notes rest
      where scope = value Scope rev
