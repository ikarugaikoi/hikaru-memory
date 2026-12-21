-- | 核の外（Python の道具）に、直しの読み方を貸す口。読むだけで、ファイルも時計も見ない。
-- 夕顔と記録は、呼ぶ側がいつもの読み方で読んだものを、そのまま渡してくる。
-- ここは値の出し入れだけをする。語の形、鎖、位置の決め方、注の言い方は、
-- Yuugao / Parse / Check / Annotate / Delivery にあるものを、そのまま呼ぶ。
--
-- 番号（doc・record）は呼ぶ側が振る。覚えているのは、この進程が生きているあいだだけで、
-- 古いものから忘れる。忘れた番号には unknown_doc / unknown_record と答え、呼ぶ側が渡し直す。
-- 頼みに seq（整数）があれば、答えにも同じ seq を付けて返す（呼ぶ側が、どの頼みの答えかを確かめる）。
module Hikaru.Memory.Correction.Wire (State, protocol, start, step) where

import Data.List (intercalate, nub)
import qualified Data.Map.Strict as M
import qualified Data.Set as S
import Data.Maybe (fromMaybe)
import qualified Data.Vector as V
import Hikaru.Compat.Json
import Hikaru.Conversation.Types (Speaker(..))
import Hikaru.Memory.Correction.Annotate (Frame(..), chunkNotes, hits, walk)
import Hikaru.Memory.Correction.Check (checkIndex)
import Hikaru.Memory.Correction.Delivery
import Hikaru.Memory.Correction.Parse (chain, tip)
import Hikaru.Memory.Correction.Types

-- | 口の版。Python 側の `_misekechi.PROTOCOL` と同じ数でなければ、話を始めない。
protocol :: Integer
protocol = 2

-- 見立てと、記録ごとの下ごしらえは、聞かれたときに一度だけ作る。
data Doc = Doc Yuugao (Either CorrectionError (Either Reason Flags)) [(Integer,Prepared)]
data Record = Record { recordName :: String, recordChunks :: [String], recordFrames :: Either CorrectionError [Frame] }
data State = State [(Integer,Doc)] [(Integer,Record)]

start :: State
start = State [] []

keepDocs, keepRecords :: Int
keepDocs = 8
keepRecords = 64

-- ---------- 値を組む ----------

str :: String -> Value
str = String . pyStringFromChars
int :: Int -> Value
int = Number . PyInteger . toInteger
list :: [Value] -> Value
list = Array . V.fromList
object :: [(String,Value)] -> Value
object pairs = objectFromPairs [(pyStringFromChars key,v) | (key,v) <- pairs]
ok :: Value -> Value
ok v = object [("ok",v)]
refuse :: String -> Value
refuse code = object [("error",str code)]

-- もとの Python が、同じところで上げていた例外の種類と文。
raised :: CorrectionError -> Value
raised err = list $ map str $ case err of
  SinceAfterCalendar -> ["ValueError","year 10000 is out of range"]
  BeforeCalendar -> ["OverflowError","date value out of range"]
  YuugaoSyntax _ -> ["Syntax","yuugao"]
  RecordSyntax _ -> ["Syntax","record"]
raise :: CorrectionError -> Value
raise err = object [("raise",raised err)]
answer :: Either CorrectionError Value -> Value
answer = either raise ok

-- ---------- 値を読む ----------

look :: String -> Value -> Maybe Value
look key (Object pairs) = lookup (pyStringFromChars key) (objectPairs pairs)
look _ _ = Nothing
text :: Value -> Maybe String
text (String s) = Just (pyStringToChars s)
text _ = Nothing
whole :: Value -> Maybe Integer
whole (Number (PyInteger n)) = Just n
whole _ = Nothing
small :: Value -> Maybe Int
small v = do
  n <- whole v
  if abs n < 2^(31::Int) then Just (fromInteger n) else Nothing
flag :: Value -> Maybe Bool
flag (Bool b) = Just b
flag _ = Nothing
items :: Value -> Maybe [Value]
items (Array vs) = Just (V.toList vs)
items _ = Nothing

-- ---------- 夕顔の形 ----------

speaker :: Maybe Speaker -> String
speaker (Just HumanSpeaker) = "ふ"
speaker (Just Claude) = "わたし"
speaker Nothing = ""

numbering :: Ord k => [k] -> M.Map k Int
numbering keys = M.fromList (zip keys [0..])

problem :: M.Map EntryKey Int -> Problem -> Value
problem entNo p = list [int (problemLine p),int (entNo M.! problemEntry p),maybe Null str (problemId p)
                       ,str (problemMessage p),Bool (problemStop p)]

shape :: Yuugao -> Value
shape doc = object
  [ ("lines",int (length (indexLines doc)))
  , ("entries",list [list [str (entryName e),int (entryStart e),int (entryEnd e)
                          ,maybe Null (\(a,b) -> list [int a,int b]) (entryBlock e)
                          ,list (map (int . revNo) (entryRevisions e))] | e <- indexEntries doc])
  , ("revs",list (map revision revs))
  , ("by_id",list [list [str rid,int n] | (n,rid) <- firsts])
  , ("next",list [list [str p,int (revNo key)] | p <- nub prevs, Just key <- [M.lookup p (indexNext doc)]])
  , ("probs",list (map (problem entNo) (indexProblems doc)))
  , ("tips",list [int (revNo (revisionNo (tip doc r))) | r <- revs])
  , ("chains",list [list [int (revNo (revisionNo p)) | p <- chain doc r] | r <- revs]) ]
  where
    revs = indexRevisions doc
    revNumbers = numbering (map revisionNo revs)
    entNo = numbering (map entryNo (indexEntries doc))
    revNo key = revNumbers M.! key
    -- 番号ごとに、初めて正しく登録された直し。Python の dict と同じく、書かれた順に。
    firsts = [(n,rid) | (n,r) <- zip [0..] revs, let rid = revisionId r, M.lookup rid (indexById doc) == Just (revisionNo r)]
    prevs = [p | r <- revs, Just p <- [revisionPrev r], not (null p)]
    revision r = list
      [ str (revisionId r), str (revisionKindText r), int (entNo M.! revisionEntry r)
      , list [list [str (fieldName key),str v] | (key,v) <- revisionFields r]
      , list [list [str (traceName tr),str (tracePlace tr),str (speaker (traceSpeaker tr)),str (traceClue tr)
                   ,int (traceLine tr),str (normName (traceName tr)),Bool (traceValidName tr)] | tr <- revisionTraces r]
      , maybe Null str (revisionPrev r), int (revisionStart r), int (revisionEnd r), int (revisionIndent r) ]

screening :: Yuugao -> Either CorrectionError (Either Reason Flags) -> Value
screening doc verdict = case verdict of
  Left err -> raise err
  Right (Left reason) -> object [("withhold",str (reasonCode reason))]
  Right (Right fl) -> object
    [ ("uncertain",list (map (int . (entNo M.!)) (S.toAscList (uncertain fl))))
    , ("unanchored",list (map (int . (entNo M.!)) (S.toAscList (unanchored fl))))
    , ("branches",list (map str (S.toAscList (branches fl)))) ]
  where entNo = numbering (map entryNo (indexEntries doc))

frame :: Frame -> Value
frame f = list [str (frameText f),list (map str (frameHeads f)),str (speaker (frameWho f)),maybe Null (str . show) (frameDay f)]

settled :: Verdict -> Value
settled (Verdict days end) = object $ ("days",list (map (list . map str) days)) : case end of
  Stop reason -> [("stop",str (reasonCode reason))]
  Deliver note refs -> [("note",str note),("refs",list (map str refs))]
  Fail err -> [("raise",raised err)]

-- ---------- 覚えておくもの（新しいものが先頭） ----------

remember :: Int -> Integer -> a -> [(Integer,a)] -> [(Integer,a)]
remember keep key v known = take keep ((key,v) : filter ((/=key) . fst) known)

-- ---------- 一つの頼みに答える ----------

-- | 純関数。答えられない頼みには、決まった名前だけを返す（中身は返さない）。
step :: State -> Value -> (State,Value)
step st request = case (look "seq" request >>= whole,answer1 st request) of
  (Just n,(next,Object pairs)) -> (next,objectFromPairs (objectPairs pairs ++ [(pyStringFromChars "seq",Number (PyInteger n))]))
  (_,result) -> result

answer1 :: State -> Value -> (State,Value)
answer1 st@(State docs records) request = fromMaybe (st,refuse "bad_request") $ do
  op <- look "op" request >>= text
  case op of
    "hello" -> do
      wanted <- look "protocol" request >>= whole
      pure (st,if wanted == protocol then ok (object [("protocol",Number (PyInteger protocol))]) else refuse "protocol_mismatch")
    "open" -> do
      key <- look "doc" request >>= whole
      source <- look "text" request >>= text
      screened <- look "index" request >>= flag
      pure $ case parseYuugao source of
        Left _ -> (st,refuse "core_syntax")
        Right parsed ->
          let seen = flags parsed
              body = ("shape",shape parsed) : [("index",screening parsed seen) | screened]
          in (State (remember keepDocs key (Doc parsed seen []) docs) records,ok (object body))
    "record" -> do
      key <- look "record" request >>= whole
      name <- look "name" request >>= text
      chunks <- look "chunks" request >>= items >>= mapM text
      -- 同じ番号で渡し直されたら、その番号で作ってあった下ごしらえは捨てる（前の中身のものだから）。
      let fresh (dkey,Doc parsed seen prepared) = (dkey,Doc parsed seen (filter ((/=key) . fst) prepared))
      pure (State (map fresh docs) (remember keepRecords key (Record name chunks (walk name (intercalate "\n\n" chunks))) records),ok Null)
    "norm_name" -> do
      names <- look "names" request >>= items >>= mapM text
      pure (st,ok (list (map (str . normName) names)))
    "walk" -> do
      name <- look "name" request >>= text
      source <- look "text" request >>= text
      pure (st,answer (list . map frame <$> walk name source))
    _ -> do
      key <- look "doc" request >>= whole
      case lookup key docs of
        Nothing -> pure (st,refuse "unknown_doc")
        Just doc -> withDoc op key doc
  where
    -- 使った夕顔と記録は、先頭へ。
    kept key doc recs = State (remember keepDocs key doc docs) recs
    record = do
      key <- look "record" request >>= whole
      pure (key,(\found -> (found,remember keepRecords key found records)) <$> lookup key records)
    forgotten key doc = (kept key doc records,refuse "unknown_record")
    withDoc op key doc@(Doc parsed screened prepared) = case op of
      "index" -> pure (kept key doc records,ok (screening parsed screened))
      "check" -> do
        given <- look "records" request
        contents <- case given of
          Null -> Just Nothing
          _ -> Just . M.fromList <$> (items given >>= mapM (\pair -> case items pair of
                 Just [name,body] -> (,) <$> text name <*> text body
                 _ -> Nothing))
        pure (kept key doc records,answer $ do
          (problems,bad) <- checkIndex parsed contents
          let entNo = numbering (map entryNo (indexEntries parsed))
          pure (object [("problems",list (map (problem entNo) problems)),("bad",list [int (entNo M.! e) | e <- S.toAscList bad])]))
      "notes" -> do
        withNow <- look "with_now" request >>= flag
        (_,found) <- record
        pure $ case found of
          Nothing -> forgotten key doc
          Just (r,recs) -> (kept key doc recs,answer $ do
            rows <- chunkNotes parsed (recordName r) (recordChunks r) withNow
            pure (list [list [int j,list (map str notes)] | (j,notes) <- rows]))
      "hits" -> do
        (_,found) <- record
        pure $ case found of
          Nothing -> forgotten key doc
          Just (r,recs) -> (kept key doc recs,answer $ do
            frames <- recordFrames r
            pure (list [list [int n,int k,list (map int (fst (hits tr frames (recordName r))))]
                       | (n,rev) <- zip [0..] (indexRevisions parsed), (k,tr) <- zip [0..] (revisionTraces rev)
                       , normName (traceName tr) == recordName r]))
      "hits1" -> do
        n <- look "rev" request >>= small
        k <- look "trace" request >>= small
        walked <- look "walk" request >>= text
        source <- look "text" request >>= text
        name <- look "name" request >>= text
        let revs = indexRevisions parsed
        traces <- if n < 0 || n >= length revs then Nothing else Just (revisionTraces (revs !! n))
        tr <- if k < 0 || k >= length traces then Nothing else Just (traces !! k)
        pure (kept key doc records,answer $ do
          frames <- walk walked source
          let (found,why) = hits tr frames name
          pure (list [list (map int found),str why]))
      -- 二度に分けて聞かれる。一度め（record が無い）は、記録を読まなくても決まるところまでで、
      -- 記録の番号も断片の番号も見ない。記録が要るときだけ need を返し、二度め（record つき）で、
      -- その記録の名前と断片の番号が合っているかを確かめてから決める。
      "correction" -> do
        name <- look "name" request >>= text
        things <- look "things" request >>= items >>= mapM text
        i <- look "i" request >>= small
        fl <- case screened of
          Right (Right fl) -> Just fl
          _ -> Nothing       -- 見立てを通っていない夕顔では、届けるかどうかを聞けない
        let need = (kept key doc records,ok (object [("need",Bool True)]))
        case early parsed fl name things of
          Decided end -> pure (kept key doc records,ok (settled (Verdict [] end)))
          NeedsRecord -> case look "record" request of
            Nothing -> pure need
            Just Null -> pure need
            Just _ -> do
              (rkey,found) <- record
              pure $ case found of
                Nothing -> forgotten key doc
                Just (r,recs)
                  | recordName r /= name || i >= size || i < negate size -> (kept key doc recs,refuse "bad_request")
                  | otherwise -> case recordFrames r of
                      Left err -> (kept key doc recs,ok (settled (Verdict [] (Fail err))))
                      Right frames ->
                        let ready = fromMaybe (prepare parsed name frames (recordChunks r)) (lookup rkey prepared)
                            doc' = Doc parsed screened (remember keepRecords rkey ready prepared)
                        in (kept key doc' recs,ok (settled (decide parsed fl things ready (recordChunks r) i)))
                  where size = length (recordChunks r)
      _ -> Nothing
