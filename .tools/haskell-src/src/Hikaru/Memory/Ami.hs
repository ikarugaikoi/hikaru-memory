--
--
--
module Hikaru.Memory.Ami
  ( Ami, Yuugao, Komoku(..), Target(..), Reading(..), Shape(..)
  , readAmi, komokus, target, neighbors, entrances, isolated, companions, standing
  , readingName, parseReading, readings
  , opening, shown, survey
  , stops, markStops, notices
  , chooseGates, clauses
  ) where

import Data.Char (isAlphaNum, isAscii, toLower)
import Data.List (find, groupBy, intercalate, isSuffixOf, minimumBy, sort)
import Data.Ord (comparing)
import Data.Function (on)
import qualified Data.IntMap.Strict as IM
import qualified Data.IntSet as IS
import qualified Data.Map.Strict as M
import Data.Maybe (mapMaybe)
import qualified Data.Set as S
import qualified Data.Text as T
import Data.Time (Day, addDays)
import Hikaru.Memory.Text (strip)
import Hikaru.Memory.Yuugao

data Komoku = Komoku
  { komokuNo :: Int                        -- ^ 夕顔に書いてある順（0 から）
  , komokuName :: String
  , komokuCategory :: Maybe String         -- ^ 上の「## 」の見出し
  , komokuAliases :: [String]              -- ^ かっこの注を外した別名
  , komokuHitokoto :: String
  , komokuDescription :: [String]          -- ^ 「説明」の欄ごと（ふつうは一つ）
  , komokuWords :: [String]                -- ^ 「ユーザーの言葉」の欄ごと（ふつうは一つ）
  , komokuLinks :: [(FieldName,String)]    -- ^ つながり・同じ・同じかもしれない の宛先（書いてあるまま）
  , komokuDays :: [Day]
  } deriving (Eq, Show)

data Ami = Ami
  { amiItems :: [Komoku]
  , amiTitles :: M.Map String [Int]        -- ^ 標題（比べる形）→ その標題の項目
  , amiOwners :: M.Map String IS.IntSet    -- ^ 別名（比べる形）→ それを持つ項目
  , amiNeighbors :: IM.IntMap IS.IntSet    -- ^ 辺のある項目だけ
  }

data Target = Target Int | NoTarget | SameTitle [Int] | SharedAlias [Int] deriving (Eq, Show)

data Reading = Whole | Folded Shape deriving (Eq, Show)
data Shape = Descriptions | Entrances deriving (Eq, Show, Enum, Bounded)

readings :: [Reading]
readings = Whole : map Folded [minBound .. maxBound]

readingName :: Reading -> String
readingName Whole = "zenbun"
readingName (Folded Descriptions) = "setsumei"
readingName (Folded Entrances) = "iriguchi"

parseReading :: String -> Maybe Reading
parseReading word = find ((== word) . readingName) readings

key :: String -> String
key = map toLower . strip

commaList :: String -> [String]
commaList text = filter (not . null) (map strip (pieces text))
  where pieces rest = case break (== ',') rest of
          (one, []) -> [one]
          (one, _:more) -> one : pieces more

withoutNotes :: String -> String
withoutNotes [] = []
withoutNotes ('（':rest) = case break (== '）') rest of
  (_, _:after) -> withoutNotes after
  (_, []) -> '（' : withoutNotes rest
withoutNotes (c:rest) = c : withoutNotes rest

readAmi :: Yuugao -> Ami
readAmi doc = Ami items titles owners adjacency
  where
    categoryAt = M.fromList [(entryStart entry, categoryName category)
                            | category <- categories doc, entry <- categoryEntries category]
    items = [komoku number (M.findWithDefault Nothing (entryStart entry) categoryAt) entry
            | (number, entry) <- zip [0..] (indexEntries doc)]
    titles = M.fromListWith (flip (++)) [(key (komokuName item), [komokuNo item]) | item <- items]
    owners = M.fromListWith IS.union
      [(key alias, IS.singleton (komokuNo item)) | item <- items, alias <- komokuAliases item]
    adjacency = IM.fromListWith IS.union (concat
      [[(from, IS.singleton to), (to, IS.singleton from)]
      | item <- items, let from = komokuNo item
      , (_, written) <- komokuLinks item, Target to <- [resolve titles owners written], to /= from])

komoku :: Int -> Maybe String -> Entry -> Komoku
komoku number category entry = Komoku number (entryName entry) category
  (filter (not . null) (map (strip . withoutNotes) (concatMap commaList (values Aliases))))
  (concat (values Hitokoto)) (values Description) (values Words)
  [(field, to) | field <- linkFields, to <- concatMap commaList (values field)]
  (mapMaybe dayOf (concatMap commaList (values DateField)))
  where
    written = [(name, first ++ concatMap continued (nodeChildren node))
              | node <- entryNodes entry, Just (name, first) <- [nodeField node]]
    continued node = strip (nodeText node) ++ concatMap continued (nodeChildren node)
    values field = [text | (name, text) <- written, name == field]

linkFields :: [FieldName]
linkFields = [Connections, Same, MaybeSame]

resolve :: M.Map String [Int] -> M.Map String IS.IntSet -> String -> Target
resolve titles owners written = case M.findWithDefault [] name titles of
  [one] -> Target one
  [] -> case IS.toAscList (M.findWithDefault IS.empty name owners) of
    [one] -> Target one
    [] -> NoTarget
    several -> SharedAlias several
  several -> SameTitle several
  where name = key written

komokus :: Ami -> [Komoku]
komokus = amiItems

target :: Ami -> String -> Target
target ami = resolve (amiTitles ami) (amiOwners ami)

neighbors :: Ami -> Int -> IS.IntSet
neighbors ami number = IM.findWithDefault IS.empty number (amiNeighbors ami)

isolated :: Ami -> [Komoku]
isolated ami = [item | item <- amiItems ami, IS.null (neighbors ami (komokuNo item))]

entrances :: Ami -> [Komoku]
entrances ami = [item | item <- amiItems ami, IS.member (komokuNo item) chosen]
  where chosen = IS.fromList (chooseGates (amiNeighbors ami))

companions :: Ami -> Int -> [(FieldName, Int)]
companions ami number = S.toAscList (S.fromList (outward ++ inward))
  where
    pairs item = [(field, to) | (field, written) <- komokuLinks item, field /= Connections
                              , Target to <- [target ami written], to /= komokuNo item]
    outward = concat [pairs item | item <- amiItems ami, komokuNo item == number]
    inward = [(field, komokuNo item) | item <- amiItems ami, (field, to) <- pairs item, to == number]

-- ---------------------------------------------------------------------------

--
--
chooseGates :: IM.IntMap IS.IntSet -> [Int]
chooseGates graph = IS.toAscList (foldl' dropSpare picked (IS.toDescList picked))
  where
    points = IM.keysSet graph
    closed point = IS.insert point (IM.findWithDefault IS.empty point graph)
    picked = pick IS.empty points
    pick chosen unreached
      | IS.null unreached = chosen
      | otherwise =
          let reach point = IS.size (closed point `IS.intersection` unreached)
              next = minimumBy (comparing (\point -> (negate (reach point), point))) (IS.toAscList points)
          in pick (IS.insert next chosen) (unreached `IS.difference` closed next)
    dropSpare chosen point =
      let without = IS.delete point chosen
      in if all (\other -> not (IS.disjoint (closed other) without)) (IS.toAscList points) then without else chosen

-- ---------------------------------------------------------------------------

standingMark :: String
standingMark = "（とこは）"

clauses :: String -> [String]
clauses = filter (not . null) . map strip . go (0 :: Int) (0 :: Int) []
  where
    go _ _ current [] = [reverse current]
    go quotes parens current (c:rest)
      | c `elem` "「『" = go (quotes + 1) parens (c:current) rest
      | c `elem` "」』" = go (max 0 (quotes - 1)) parens (c:current) rest
      | quotes == 0 && c `elem` "（(" = go quotes (parens + 1) (c:current) rest
      | quotes == 0 && c `elem` "）)" = go quotes (max 0 (parens - 1)) (c:current) rest
      | quotes == 0 && parens == 0 && c == '。' = reverse current : go 0 0 [] rest
      | otherwise = go quotes parens (c:current) rest

standing :: Ami -> [(String, String)]
standing ami = [(komokuName item, strip (take (length clause - length standingMark) clause))
               | item <- amiItems ami, clause <- concatMap clauses (komokuWords item)
               , standingMark `isSuffixOf` clause, clause /= standingMark]

strayMarks :: Ami -> [(String, String)]
strayMarks ami = [(key (komokuName item), "項目" ++ quoted (komokuName item) ++ "の「ユーザーの言葉」で、" ++ standingMark
                    ++ "が「。」のあとにあります（その一条の終わりの「。」の前に書く）")
                 | item <- amiItems ami, standingMark `elem` concatMap clauses (komokuWords item)]

-- ---------------------------------------------------------------------------

preface :: Yuugao -> [String]
preface = dropBlankEnd . takeWhile body . indexLines
  where body line = not (any (`startsWith` line) ["項目の形（", "## ", "### "]) && strip line /= "---"
        startsWith prefix line = take (length prefix) line == prefix

dropBlankEnd :: [String] -> [String]
dropBlankEnd = reverse . dropWhile (null . strip) . reverse

recentDays :: Integer
recentDays = 7

howToRead, howToWrite :: [String]
howToRead =
  [ "項目の中身（別名、説明、ユーザーの言葉、直したこと、つながり、日付）は、`.tools/bin/fuutou komoku 名前` で読む"
  , "（名前は、標題か別名。いくつか並べてもいい）。細部を話す前に、読む。" ]
howToWrite = ["夕顔に書くときは、`.tools/bin/fuutou open yuugao` で開いて、冒頭から読む）", ""]

standingSection :: Ami -> [String]
standingSection ami = case standing ami of
  [] -> []
  rows -> ["## いつも手もとに置く言葉", ""] ++ ["- " ++ name ++ "：" ++ clause | (name, clause) <- rows] ++ [""]

named :: Komoku -> String
named item | null (komokuHitokoto item) = komokuName item
           | otherwise = komokuName item ++ "：" ++ komokuHitokoto item

opening :: Shape -> Day -> Yuugao -> Ami -> String
opening shape today doc ami = intercalate "\n" (preface doc ++ [""] ++ body)
  where
    name number = komokuName (amiItems ami !! number)
    body = case shape of
      Descriptions ->
        ["（ここに出しているのは、項目の名前と説明だけ。"] ++ howToRead
        ++ ["説明の末尾に（くわしくは 日付）とある項目は、ここにあるのが全部ではない。細部を話す前に、原文を見る。"]
        ++ howToWrite ++ standingSection ami ++ ["---", ""]
        ++ concat [maybe [] (\heading -> ["## " ++ heading, ""]) (komokuCategory first)
                   ++ concat [["### " ++ komokuName item] ++ ["- 説明: " ++ text | text <- komokuDescription item] ++ [""] | item <- group]
                  | group@(first:_) <- groupBy ((==) `on` komokuCategory) (amiItems ami)]
      Entrances ->
        let gates = entrances ami
            gateNumbers = IS.fromList (map komokuNo gates)
            first = addDays (1 - recentDays) today
            recent = [item | item <- amiItems ami, not (IS.member (komokuNo item) gateNumbers)
                           , any (\day -> day >= first && day <= today) (komokuDays item)]
            alone = isolated ami
        in ["（ここに出しているのは、入口と、項目の名前だけ。入口は、そこから一歩で、つながりのある項目すべてに届くように選んだもの"
           , "（つながりから算出している。入口だから大事、ということではない）。"] ++ howToRead ++ howToWrite
           ++ (if null gates then [] else
                 ["## 入口", ""]
                 ++ ["- " ++ named gate ++ "（隣：" ++ intercalate "、" (map name (IS.toAscList (neighbors ami (komokuNo gate)))) ++ "）"
                    | gate <- gates] ++ [""])
           ++ (if null recent then [] else
                 ["## この " ++ show recentDays ++ " 日に話に出た項目（入口のほか）", ""] ++ ["- " ++ named item | item <- recent] ++ [""])
           ++ (if null alone then [] else
                 ["## つながりのない項目", "", intercalate "、" (map komokuName alone), ""])
           ++ standingSection ami

-- ---------------------------------------------------------------------------

shown :: Yuugao -> Ami -> Int -> String
shown doc ami number = intercalate "\n\n" (block number : [note field ++ "\n" ++ block other | (field, other) <- companions ami number])
  where
    block n = let entry = indexEntries doc !! n
              in intercalate "\n" (dropBlankEnd (take (entryEnd entry - entryStart entry) (drop (entryStart entry) (indexLines doc))))
    note field
      | field == Same = "（同じものの、もう一つの項目）"
      | otherwise = "（同じかもしれない項目。まだ確かめていない。二つを一つにまとめて話さない）"

-- ---------------------------------------------------------------------------

quoted :: String -> String
quoted text = "「" ++ text ++ "」"

duplicated :: Ami -> [((String, Int), String)]
duplicated ami = [((name, length numbers), "標題" ++ quoted (komokuName (amiItems ami !! first)) ++ "の項目が " ++ show (length numbers) ++ " つあります（一つの標題に一つの項目）")
                 | (name, numbers@(first:_:_)) <- M.toAscList (amiTitles ami)]

dangling :: Ami -> [((String, FieldName, String), String)]
dangling ami = concat [problem item field written (target ami written) | item <- amiItems ami, (field, written) <- komokuLinks item]
  where
    place item field written = "項目" ++ quoted (komokuName item) ++ "の" ++ quoted (fieldName field) ++ "の" ++ quoted written
    names = intercalate "・" . map (quoted . komokuName . (amiItems ami !!))
    problem item field written found = case found of
      Target _ -> []
      NoTarget -> [((key (komokuName item), field, key written),
        place item field written ++ "に当たる項目がありません（項目の標題か、一つの項目だけが持つ別名で書く）")]
      SharedAlias several -> [((key (komokuName item), field, key written),
        place item field written ++ "は、" ++ names several ++ "のどれにも当たります（標題で書く）")]
      SameTitle several -> [((key (komokuName item), field, key written),
        place item field written ++ "は、同じ標題の項目が " ++ show (length several) ++ " つあって、どれのことか決まりません（先に、標題を別々にする）")]

freshIn :: Ord name => Ami -> Ami -> (Ami -> [(name, String)]) -> [String]
freshIn old new found = [message | (name, message) <- found new, S.notMember name before]
  where before = S.fromList (map fst (found old))

stops :: Ami -> Ami -> [String]
stops old new = freshIn old new duplicated ++ freshIn old new dangling

markStops :: Ami -> Ami -> [String]
markStops old new = freshIn old new strayMarks

collisions :: Ami -> [((String, [String]), String)]
collisions ami = [((alias, sort (map key names)), "別名" ++ quoted alias ++ "が、" ++ intercalate "・" (map quoted names) ++ "のどれにもあります")
                 | (alias, owners) <- M.toAscList (amiOwners ami), IS.size owners > 1
                 , let names = map (komokuName . (amiItems ami !!)) (IS.toAscList owners)]

--
mentions :: Ami -> [((String, String), String)]
mentions ami = [(pair, message) | (pair, word, message) <- found, S.size (M.findWithDefault S.empty (key word) places) < spread]
  where
    places = M.fromListWith S.union [(key word, S.singleton (fst pair)) | (pair, word, _) <- found]
    found = mentioned ami

spread :: Int
spread = 3

mentioned :: Ami -> [((String, String), String, String)]
mentioned ami =
  [ ((key (komokuName item), key (komokuName other)), word,
     quoted (komokuName item) ++ "の説明か言葉に" ++ quoted word ++ "（→ " ++ quoted (komokuName other) ++ "）")
  | item <- amiItems ami
  , let text = T.toLower (T.pack (unlines (komokuDescription item ++ komokuWords item)))
        own = S.fromList (map key (komokuName item : komokuAliases item))
        near = neighbors ami (komokuNo item)
  , other <- amiItems ami, komokuNo other /= komokuNo item, not (IS.member (komokuNo other) near)
  , Just word <- [find (\name -> S.notMember (key name) own && searchable name && occurs name text)
                       (komokuName other : komokuAliases other)] ]

searchable :: String -> Bool
searchable name = length name >= 2 && not (length name <= 2 && all (\c -> c >= '\x3040' && c <= '\x309f') name)

occurs :: String -> T.Text -> Bool
occurs name text
  | all (\c -> isAscii c && (isAlphaNum c || c `elem` " .-")) name = any apart (T.breakOnAll needle text)
  | otherwise = needle `T.isInfixOf` text
  where
    needle = T.toLower (T.pack name)
    wordChar c = isAscii c && isAlphaNum c
    apart (before, after) = not (maybe False (wordChar . snd) (T.unsnoc before))
                         && not (maybe False (wordChar . fst) (T.uncons (T.drop (T.length needle) after)))

bare :: Ami -> [(String, String)]
bare ami = [(key (komokuName gate), "入口" ++ quoted (komokuName gate) ++ "に「ひとこと」がありません") | gate <- entrances ami, null (komokuHitokoto gate)]

notices :: Ami -> Ami -> [String]
notices old new = freshIn old new collisions ++ freshIn old new mentions ++ freshIn old new bare

survey :: Ami -> String
survey ami = intercalate "\n" (
  [ "夕顔の網：" ++ show (length (amiItems ami)) ++ " 項目、辺 " ++ show edges ++ " 本。入口 " ++ show (length gates)
    ++ "、つながりのない項目 " ++ show (length alone) ++ "、いつも手もとに置く言葉 " ++ show (length (standing ami)) ++ " 条。"
  , "", "入口：" ++ intercalate "、" (map komokuName gates) ]
  ++ listed "つながりのない項目" (map komokuName alone)
  ++ listed "同じ標題の項目" (map snd (duplicated ami))
  ++ listed "宛先の決まらない辺" (map snd (dangling ami))
  ++ listed "印だけの条" (map snd (strayMarks ami))
  ++ listed "別名の重なり" (map snd (collisions ami))
  ++ listed "説明か言葉に名前が出てくるのに、つながりにないもの（同じ言葉が別のものを指していることも多い。読んで決める）" (map snd (mentions ami))
  ++ (case [komokuName gate | gate <- gates, null (komokuHitokoto gate)] of
        [] -> []
        names -> ["", "ひとことのない入口（" ++ show (length names) ++ "）：" ++ intercalate "、" names]))
  where
    gates = entrances ami
    alone = isolated ami
    edges = sum (map IS.size (IM.elems (amiNeighbors ami))) `div` 2
    listed _ [] = []
    listed heading rows = ["", heading ++ "（" ++ show (length rows) ++ "）："] ++ map ("  ・" ++) rows
