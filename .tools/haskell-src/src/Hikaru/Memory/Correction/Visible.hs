--
--
module Hikaru.Memory.Correction.Visible (visibilityNotices, terasu, terasuIntro) where

import Data.Char (isNumber)
import Data.List (intercalate, isInfixOf, nub)
import qualified Data.Map.Strict as M
import qualified Data.Set as S
import Hikaru.Memory.Text (strip)
import Hikaru.Memory.Yuugao
import qualified Hikaru.Memory.Ami as Ami

data Shown = Shown { shownDescription :: String, shownHitokoto :: String, shownStanding :: [String] } deriving (Eq, Show)

shownOf :: Ami.Ami -> M.Map String Shown
shownOf ami = M.fromList
  [ (Ami.komokuName item, Shown (unwords (Ami.komokuDescription item)) (Ami.komokuHitokoto item)
      [c | (n, c) <- Ami.standing ami, n == Ami.komokuName item])
  | item <- Ami.komokus ami ]

tips :: Yuugao -> [(Revision, [Revision])]
tips doc = [(r, earlier r) | r <- indexRevisions doc, not (M.member (revisionId r) (indexNext doc))]
  where
    limit = length (indexRevisions doc)
    earlier r = take limit (go S.empty r)
    go seen x = case revisionPrev x >>= (`M.lookup` indexById doc) of
      Just k | let y = revisionAt doc k, not (S.member (revisionId y) seen) -> y : go (S.insert (revisionId y) seen) y
      _ -> []

nowFields :: Revision -> [String]
nowFields r = filter (not . null) (map (`value` r) [Now, Since, Usually, ThisTime, OneSide, OtherSide, Scope])

retiredText :: Revision -> String
retiredText r = case revisionKind r of
  Just Misread -> value Before r
  Just Changed -> value Before r
  _ -> ""

quoted :: String -> [String]
quoted = filter ((>= 2) . length) . go
  where
    go s = case break (`elem` "「『") s of
      (_, []) -> []
      (_, open:rest) -> let close = if open == '「' then '」' else '』'
                            (inside, after) = break (== close) rest
                        in strip inside : go (drop 1 after)

numbers :: String -> [String]
numbers [] = []
numbers s@(c:rest)
  | isNumber c = let (run, after) = span (\x -> isNumber x || x `elem` "-.") s
                     run' = reverse (dropWhile (`elem` "-.") (reverse run))
                     unit = take 1 [u | u:_ <- [after], u `elem` "年月日時分歳回人枚本個%％"]
                     token = run' ++ unit
                 in [token | length run' >= 2 || not (null unit)] ++ numbers (drop (length run) s)
  | otherwise = numbers rest

anchors :: String -> [String]
anchors text = nub (quoted text ++ numbers text)

markers :: [String]
markers = ["未確認", "たぶん", "かもしれない", "分からない", "わからない", "聞いていない", "とは限らない", "らしい"]

visible :: Shown -> String
visible s = unlines (shownDescription s : shownHitokoto s : shownStanding s)

visibilityNotices :: Yuugao -> Yuugao -> [String]
visibilityNotices old new = concatMap entryNotices names
  where
    oldShown = shownOf (Ami.readAmi old)
    newShown = shownOf (Ami.readAmi new)
    oldTips = M.fromList [(revisionId r, (r, e)) | (r, e) <- tips old]
    byEntry = M.fromListWith (flip (++)) [(revisionEntryName r, [(r, e)]) | (r, e) <- tips new]
    names = M.keys byEntry
    sameRevision a b = revisionKindText a == revisionKindText b && nowFields a == nowFields b && retiredText a == retiredText b
    entryNotices name =
      let ts = byEntry M.! name
          before = M.lookup name oldShown
          after = M.findWithDefault (Shown "" "" []) name newShown
          freshTip (r, _) = maybe True (\(o, _) -> not (sameRevision o r)) (M.lookup (revisionId r) oldTips)
          fresh = filter freshTip ts
          shownChanged = maybe True (/= after) before
          oldDesc = maybe "" shownDescription before
          newDesc = shownDescription after
          wasThere phrase = maybe False ((phrase `isInfixOf`) . visible) before
          lost = nub [ phrase | (r, _) <- ts, phrase <- anchors (unwords (nowFields r))
                     , phrase `isInfixOf` oldDesc, not (phrase `isInfixOf` newDesc) ]
          lostMarkers = [m | m <- markers, m `isInfixOf` oldDesc, not (m `isInfixOf` newDesc)]
          back = nub [ (revisionId r, revisionKind r, phrase)
                     | (r, _) <- ts, phrase <- quoted (retiredText r)
                     , not (phrase `isInfixOf` unwords (nowFields r)), phrase `isInfixOf` visible after
                     , not (wasThere phrase) || freshTip (r, []) ]
          superseded = nub [ (revisionId p, phrase)
                           | (r, ps) <- ts, p <- ps, phrase <- quoted (value Now p)
                           , not (phrase `isInfixOf` unwords (nowFields r)), phrase `isInfixOf` visible after, not (wasThere phrase) ]
          doubled = [ s | s <- nub (sentences newDesc), length (filter (== s) (sentences newDesc)) > 1
                        , length (filter (== s) (sentences oldDesc)) < 2 ]
          missing = nub [ phrase | (r, _) <- fresh, phrase <- anchors (unwords (nowFields r)), not (phrase `isInfixOf` visible after) ]
          ids = unwords ["〔直 " ++ revisionId r ++ "〕" | (r, _) <- ts]
          heading
            | not (null fresh) = ["項目「" ++ name ++ "」：直しが増えた・変わった。いま効いている直し " ++ ids
                                  ++ " と、説明を照らす（誰のことか・いつからか・どんな場合か・どこまで確かか。`fuutou misekechi --terasu " ++ name ++ "`）"]
            | shownChanged = ["項目「" ++ name ++ "」：説明・ひとこと・（とこは）が変わった。いま効いている直し " ++ ids
                              ++ " が、まだ見えるかを照らす（`fuutou misekechi --terasu " ++ name ++ "`）"]
            | otherwise = []
          details = concat
            [ ["説明から消えた、直しの言い方：" ++ joinQ lost ++ "（同じことを別の言い方で書いていれば、それでよい）" | not (null lost)]
            , ["説明から消えた、確かさの言い方：" ++ joinQ lostMarkers ++ "（確かになったのでなければ、戻す）" | not (null lostMarkers)]
            , [ "取り下げた受け取り方の言い方が出ている：〔直 " ++ rid ++ "〕「" ++ phrase ++ "」"
                ++ (if kind == Just Changed then "（いつからより前のことだと分かるように書いてあれば、それでよい）" else "（いまのこととして書いていないか）")
              | (rid, kind, phrase) <- back ]
            , [ "前の直しの「いま」（もう取り下げたもの）の言い方が出ている：〔直 " ++ rid ++ "〕「" ++ phrase ++ "」" | (rid, phrase) <- superseded ]
            , [ "説明に同じ文が二度：「" ++ s ++ "」" | s <- doubled ]
            , [ "新しい直しの言い方で、説明・ひとこと・（とこは）にないもの：" ++ joinQ missing ++ "（同じことを別の言い方で書いていれば、それでよい）" | not (null missing) ]
            ]
      in [concat (heading ++ map ("\n    " ++) details) | not (null heading && null details)]
    joinQ xs = concat ["「" ++ x ++ "」" | x <- xs]

sentences :: String -> [String]
sentences = filter ((>= 8) . length) . map strip . splitOn '。'
  where splitOn c s = case break (== c) s of (a, []) -> [a]; (a, _:b) -> a : splitOn c b

terasuIntro :: String
terasuIntro = intercalate "\n"
  [ "いま効いている直しを、開場に出る欄と並べる（読むだけ。何も書かない）。"
  , "直したことを書いたときと、その項目の説明をあとで書き直すときは、いま有効な直しを一つずつ確かめる。"
  , "次の開場で説明を読んだ自分に、誰のことか、いつからか、どんな場合か、どこまで確かなのかが伝わるようにする。"
  , "ひとことや関連する項目に古い受け取り方が残っていないかも見る。食い違いは勝手に決着させない。前の記録や本人の言葉は書き換えない。"
  , "（「説明にない言い方」は文字で探しただけ。同じことを別の言い方で書いていれば、それでよい）" ]

terasu :: Yuugao -> [String] -> Either String String
terasu doc wanted = do
  chosen <- if null wanted then pure Nothing else Just <$> mapM pick wanted
  let byEntry = M.fromListWith (flip (++)) [(revisionEntryName r, [(r, e)]) | (r, e) <- tips doc]
      keep name = maybe True (name `elem`) chosen
      blocks = [block name ts | (name, ts) <- M.toList byEntry, keep name]
  pure (intercalate "\n\n" (terasuIntro : if null blocks then ["いま効いている直しは、ありません。"] else blocks))
  where
    ami = Ami.readAmi doc
    shown = shownOf ami
    pick name = case Ami.target ami name of
      Ami.Target n -> Right (Ami.komokuName (Ami.komokus ami !! n))
      Ami.SameTitle (n:_) -> Right (Ami.komokuName (Ami.komokus ami !! n))
      Ami.SharedAlias ns -> Left ("「" ++ name ++ "」は、いくつかの項目の別名です：" ++ intercalate "、" [Ami.komokuName (Ami.komokus ami !! n) | n <- ns])
      _ -> Left ("その名前の項目はありません：「" ++ name ++ "」")
    block name ts =
      let s = M.findWithDefault (Shown "" "" []) name shown
          here = visible s
      in intercalate "\n" $
           ["### " ++ name, "- 説明（開場に出る）: " ++ shownDescription s]
           ++ ["- ひとこと（入口の読み方で出る）: " ++ shownHitokoto s | not (null (shownHitokoto s))]
           ++ ["- （とこは）: " ++ c | c <- shownStanding s]
           ++ concat [ ["- 〔直 " ++ revisionId r ++ "〕" ++ revisionKindText r]
                       ++ ["  - " ++ fieldName f ++ ": " ++ v | f <- [Now, Since, Usually, ThisTime, OneSide, OtherSide, Scope], let v = value f r, not (null v)]
                       ++ ["  - 説明・ひとこと・（とこは）にない言い方: " ++ q xs | let xs = [a | a <- anchors (unwords (nowFields r)), not (a `isInfixOf` here)], not (null xs)]
                       ++ ["  - 取り下げた受け取り方の言い方が出ている: " ++ q xs | let xs = [a | a <- quoted (retiredText r), not (a `isInfixOf` unwords (nowFields r)), a `isInfixOf` here], not (null xs)]
                       ++ ["  - 前の直し 〔直 " ++ revisionId p ++ "〕 の「いま」の言い方が出ている: " ++ q xs
                          | p <- ps, let xs = [a | a <- quoted (value Now p), not (a `isInfixOf` unwords (nowFields r)), a `isInfixOf` here], not (null xs)]
                     | (r, ps) <- ts ]
    q xs = concat ["「" ++ x ++ "」" | x <- xs]
