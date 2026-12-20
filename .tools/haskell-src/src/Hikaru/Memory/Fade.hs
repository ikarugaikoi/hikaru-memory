-- | Pure decisions over parsed strobe documents. A plan keeps its original
-- document and eligible titles together; callers cannot forge an allow-list.
module Hikaru.Memory.Fade
  ( Guard(..), FadeError(..), FadePlan, planFade, selectedDays
  , oldMarks, check, report ) where

import Data.List (dropWhileEnd, intercalate, isInfixOf, mapAccumL, nub, sort, sortOn)
import qualified Data.Map.Strict as M
import qualified Data.Set as S
import Data.Maybe (isJust)
import Data.Time (addDays, toGregorian)
import Hikaru.HouseDay (HouseDay, houseDayDate)
import Hikaru.Memory.Text
import Hikaru.Memory.Strobe
import Hikaru.Memory.FadePolicy
import Hikaru.Memory.FadeInstructions (how)

data Guard = Guard { guardClue :: String, guardIds :: [String], guardEntry :: String }
  deriving (Eq, Show)
data FadeError = InvalidDateTitle Title | CutoffBeforeCalendar | GuardWithoutIds Guard
  deriving (Eq, Show)
data FadePlan = FadePlan Strobe [(Step,[(Title,Int)])] deriving (Eq, Show)

older :: HouseDay -> Title -> Either FadeError Bool
older today title = case titlePeriod title of
  Daily (InvalidDay _ _ _) -> Left (InvalidDateTitle title)
  Daily (ValidDay day) ->
    let cutoff=addDays (-ageDays) (houseDayDate today); (year,_,_)=toGregorian cutoff
    in if year<1 then Left CutoffBeforeCalendar else Right (houseDayDate day<cutoff)
  Monthly _ _ -> Right False
  Undated -> Right False

planFade :: HouseDay -> Strobe -> Either FadeError FadePlan
planFade today doc = FadePlan doc . filter (not . null . snd) <$> mapM pick fadingSteps
  where
    pick step = (step,) <$> choose (layerSize doc (fromLayer step)-limit step) (layerDays doc (fromLayer step))
    choose over _ | over<=0 = Right []
    choose _ [] = Right []
    choose over ((title,size):rest) = do
      eligible <- older today title
      if eligible then ((title,size):) <$> choose (over-size) rest else Right []

selectedDays :: FadePlan -> [(Layer,[(Title,Int)])]
selectedDays (FadePlan _ selected) = [(fromLayer step,days) | (step,days)<-selected]
-- | The old sections in order, each with whether the plan lists it. A title
-- may stand twice in one layer: the plan takes sections from the top, so it is
-- the section's place that is listed, never every section of that title.
listedSections :: FadePlan -> [((Maybe Layer,Section),Bool)]
listedSections (FadePlan old selected) = snd (mapAccumL step quota (locatedSections old))
  where
    quota = M.fromList [(fromLayer move,length days) | (move,days)<-selected]
    -- Without layer headings every section belongs to the newest layer.
    home layer = maybe (if null (layerHeadings old) then Just Konogoro else Nothing) Just layer
    step left located@(layer,_) = case home layer >>= \l -> (l,) <$> M.lookup l left of
      Just (l,n) | n>0 -> (M.insert l (n-1) left,(located,True))
      _ -> (left,(located,False))

kept :: Entry -> Bool
kept entry = case entryMark entry of Kept _ -> True; Unmarked -> False; LegacyKeep -> False
oldMarks :: Strobe -> [String]
oldMarks doc = [snip 24 (strip (entryText e)) | e<-strobeLines doc,entryMark e==LegacyKeep]
sections :: Strobe -> [(String,String)]
sections doc = [(titleText (sectionTitle s),sectionBody s) | (_,s)<-locatedSections doc]
layered :: Strobe -> [(Maybe Layer,String,String)]
layered doc = [(layer,titleText (sectionTitle s),sectionBody s) | (layer,s)<-locatedSections doc]

hits :: [Guard] -> String -> [Guard]
hits guard line = [g | g<-guard,nfc (guardClue g) `isInfixOf` nfc line,
                      not (any (\rid -> ("〔直 "++rid++"〕") `isInfixOf` line) (guardIds g))]

-- A line is excused only where it stood: before the first section of the same
-- layer, or in a section outside the plan with the same title, once for each
-- time it stood there. A listed day left exactly as it was is not walked, once.
-- Lines of a listed day are checked wherever they land, word for word or not;
-- kept lines of the old document stay exempt.
guarded :: FadePlan -> Strobe -> [Guard] -> Either FadeError [String]
guarded plan@(FadePlan old _) new guard = walk [] S.empty stay (placed new)
  where
    key = squeeze . nfc
    marked = listedSections plan
    listedOnes = [at | (at,True)<-marked]
    others = [at | (at,False)<-marked]
    place3 (layer,s) = (layer,titleText (sectionTitle s),sectionBody s)
    placed doc = [(Left layer,e) | (layer,es)<-prefixes doc,e<-es]
              ++ [(Right (titleText (sectionTitle s)),e) | (s,False)<-snd (mapAccumL leave (counts (map place3 listedOnes)) (locatedSections doc)),e<-sectionLines s]
    -- Each listed section answers for one copy of itself, a second one is walked.
    leave left at@(_,s) | count (place3 at) left>0 = (M.adjust (subtract 1) (place3 at) left,(s,True))
                        | otherwise = (left,(s,False))
    stay = M.fromListWith (M.unionWith (+)) $
      [(Left layer,counts (map (key . entryText) es)) | (layer,es)<-prefixes old] ++
      [(Right (titleText (sectionTitle s)),counts (map (key . entryText) (sectionLines s))) | (_,s)<-others]
    fading = S.fromList [key (entryText e) | (_,s)<-listedOnes,e<-sectionLines s]
    keptBefore = S.fromList [key (entryText e) | e<-strobeLines old,kept e]
    walk result _ _ [] = Right (reverse result)
    walk result told left ((place,entry):rest)
      | null k || kept entry && S.member k keptBefore = walk result told left rest
      | count k here>0 = walk result told (M.insert place (M.adjust (subtract 1) k here) left) rest
      | S.member k fading = do
          -- Baseline checks told after every item, including repeated clues.
          (out,next) <- addHits result told line (hits guard line)
          walk out next left rest
      | otherwise = do
          found <- mapM (message True line) (hits guard line)
          walk (reverse found++result) told left rest
      where line=rstrip (entryText entry); k=key line; here=M.findWithDefault M.empty place left
    addHits result told _ [] = Right (result,told)
    addHits result told line (g:rest)
      | S.member (key line,guardClue g) told = addHits result told line rest
      | otherwise = do
          value <- message False line g
          addHits (value:result) (S.insert (key line,guardClue g) told) line rest
    message fresh line g = case guardIds g of
      [] -> Left (GuardWithoutIds g)
      ids -> Right ((if fresh then "新しく書いた行に、取り下げた受け取り方がそのまま入っています:「" else "薄める日の行に、取り下げた受け取り方がそのまま残っています:「")
        ++guardClue g++"」（夕顔「"++guardEntry g++"」〔直 "++maximum ids++"〕）。"
        ++(if fresh then "落とすか、番号を添えて、そのときの受け取り方として書く: "
            else "一字も変えずに移す行でも、前の受け取り方は持ち越さない。落とすか、番号を添えて、そのときの受け取り方として書く: ")++snip 40 line)

counts :: Ord a => [a] -> M.Map a Int
counts = M.fromListWith (+) . map (\x->(x,1))
count :: Ord a => a -> M.Map a Int -> Int
count = M.findWithDefault 0

check :: FadePlan -> Strobe -> [Guard] -> Either FadeError [String]
check plan@(FadePlan old _) new guard = do
  extras <- if null guard then Right [] else guarded plan new guard
  pure (headingProblems++orderProblem++leadProblems++retained++duplicates++bodyProblems++moved++extras)
  where
    others = [at | (at,False)<-listedSections plan]
    sharedTitles = S.fromList [titleText (sectionTitle s) | ((_,s),True)<-listedSections plan]
    oldHeads = layerHeadings old
    newHeads = layerHeadings new
    headingProblems = concatMap checkHead layerOrder
    checkHead layer = ["層の見出し「# "++name++"」が消えています" | layer `elem` oldHeads,null found]
                  ++["層の見出し「# "++name++"」が二つ以上あります" | length found>1]
      where found=filter (==layer) newHeads; name=layerName layer
    orderProblem = ["層の順序が崩れています（"++intercalate " → " (map layerName layerOrder)++"、の順）" | nub newHeads/=sort (nub newHeads)]
    os=sections old; ns=sections new
    oc=counts (map fst os); nc=counts (map fst ns)
    -- Kept lines are counted over the whole document, wherever they stand. Only
    -- a line that still reads as kept, by the same mark, answers for one.
    retained=snd (foldl' keepLine (counts [(k,squeeze (entryText e)) | e<-strobeLines new,Kept k<-[entryMark e]],[]) (strobeLines old))
    keepLine (left,probs) e = case entryMark e of
      Kept k | count (k,squeeze line) left>0 -> (M.adjust (subtract 1) (k,squeeze line) left,probs)
             | otherwise -> (left,probs++[keepMark k++"の行が消えているか、変わっています: "++snip 24 line])
      _ -> (left,probs)
      where line=rstrip (entryText e)
    -- What stands before the first section (the file's own lines, and each
    -- layer from its heading) is never on the list: it stays word for word.
    leads doc=[(layer,dropWhileEnd null (dropWhile null (map (rstrip . entryText) es))) | (layer,es)<-prefixes doc]
    leadProblems=snd (foldl' keepLead (counts (leads new),[]) (leads old))
    keepLead (left,probs) item@(layer,block)
      | count item left>0 = (M.adjust (subtract 1) item left,probs)
      | otherwise = (left,probs++[maybe "ファイルの冒頭（最初の見出しより前）" (\l->"「# "++layerName l++"」の見出しから最初の「##」まで") layer
                                  ++"が変わっています（ここは一字も変えない）"++concat [": "++snip 24 line | line<-take 1 lost]])
      where after=concat [b | (y,b)<-leads new,y==layer]
            lost=[line | line<-block,not (null line),line `notElem` after]
    duplicates=["見出し「"++title++"」が二つ以上あります" | (title,k)<-M.toAscList nc,k>1,k>count title oc]
    bodyProblems=snd (foldl' checkBody (counts ns,[]) (map snd others))
    checkBody (left,probs) section
      | count item left>0 = (M.adjust (subtract 1) item left,probs)
      | count title nc==0 = (left,probs++["「"++title++"」が消えています（薄めてよい日ではありません）"])
      | Monthly _ _ <- titlePeriod (sectionTitle section) =
          let have=S.fromList [squeeze (entryText e) | (_,s)<-locatedSections new,titleText (sectionTitle s)==title,e<-sectionEntries s]
              lost=[line | e<-sectionEntries section,let line=rstrip (entryText e),not (null (strip line)),S.notMember (squeeze line) have]
          in (left,probs++["「"++title++"」から行が消えています（月のまとめは足すだけ）: "++snip 24 line | line<-take 1 lost])
      | count title nc<count title oc = (left,probs++["「"++title++"」が "++show (count title oc)++" つあったのに "++show (count title nc)++" つになっています（薄めてよい日ではありません）"])
      | otherwise = (left,probs++["「"++title++"」の本文が変わっています（薄めてよい日ではありません）"])
      where title=titleText (sectionTitle section); body=sectionBody section; item=(title,body)
    ol=[(layer,titleText (sectionTitle s),sectionBody s) | (layer,s)<-others]; nl=layered new
    -- A title that also has a listed section is followed by its body.
    place (l,t,b) = (l,t,if S.member t sharedTitles then Just b else Nothing)
    was=counts (map place ol); now=counts (map place nl)
    anywhere t b = any (\(_,t2,b2)->t2==t && maybe True (==b2) b) nl
    nowOrder=nub [(l,t) | (l,t,_)<-nl]
    sortKey ((layer,title,_),_)=(layer,title)
    moved = if not (any (\(l,_,_)->isJust l) (layered old)) then [] else
      ["「"++title++"」が別の層に移っています（「"++maybe "層の外" layerName layer++"」→ "++there layer title++"。薄めてよい日ではありません）"
      | (at@(layer,title,body),k)<-sortOn sortKey (M.toList was),anywhere title body,count at now<k]
    there layer title = let labels=["「"++layerName l++"」" | (Just l,t)<-nowOrder,t==title,Just l/=layer]
                        in if null labels then "層の外" else intercalate "、" labels

comma :: Int -> String
comma number = reverse (intercalate "," (parts (reverse (show number))))
  where parts []=[]; parts text=take 3 text:parts (drop 3 text)

report :: FadePlan -> String
report (FadePlan doc selected) =
  intercalate "\n" (headLine:if null selected then ["きょうは、薄めるものはありません。"] else concatMap block selected++["",how])
  where
    note Konogoro="（目安 "++comma (limit RecentToMiddle)++"。一か月以内の日は動かさない）"
    note SukoshiMae="（目安 "++comma (limit MiddleToOld)++"）"
    note Mukashi=""
    headLine="ストロボメモリーの重さ："++intercalate "、" [layerName l++" "++comma (layerSize doc l)++" 字"++note l | l<-reverse layerOrder]++"。"
    block (step,pick) = ("\n「"++layerName (fromLayer step)++"」が重くなっています。古いほうから、次の日を「"++layerName (toLayer step)++"」に移してください（薄めてよいのは、この日だけ）：")
                     : ["  ・"++titleText title++"（"++comma size++" 字）"++which step i title | (i,(title,size))<-zip [0::Int ..] pick]
    which step i title = let same=[j | (j,(t,_))<-zip [0..] (layerDays doc (fromLayer step)),titleText t==titleText title]
      in if length same<2 then "" else "（同じ見出しが "++show (length same)++" つあるうちの、上から "++show (length (filter (<=i) same))++" つめだけ）"
