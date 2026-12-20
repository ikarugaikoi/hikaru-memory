{-# LANGUAGE OverloadedStrings #-}
-- | Session-scoped status snapshots and explicit completion updates. Sealed
-- commits and progress updates deliberately remain separate, ordered writes,
-- matching recovery behavior when an intermediate operation fails.
module Hikaru.Fuutou.Progress
  ( commandStatus, commandDiary, commandRead, commandReadCheck, commandDone, chunkHeads, readHeads, commandMark ) where
import Control.Applicative ((<|>))
import Control.Monad (filterM,foldM,forM,forM_,unless,when,guard)
import Crypto.Hash (Digest,SHA256,hash)
import Data.Char (isDigit)
import Data.List (intercalate,nub,stripPrefix)
import Data.Maybe (isJust,isNothing,listToMaybe,mapMaybe)
import qualified Data.Set as S
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time
import Hikaru.Compat.Json (Value(..),objectFromPairs,objectPairs,pyStringFromText,pyStringToText)
import Hikaru.Compat.Unicode (pyIsDecimal)
import Hikaru.Shirushi.Analyze
import Hikaru.Shirushi.Workflow
import Hikaru.HouseDay (houseDayDate, houseDayNamed)
import qualified Hikaru.Shirushi.Json as Json
import qualified Hikaru.Shirushi.Syntax as Syntax
import qualified Hikaru.Shirushi.Parse as Parse
import qualified Hikaru.Shirushi.Render as Render
import Hikaru.Shirushi.Repeats
import Hikaru.Shirushi.Types hiding (Result)
import Hikaru.Fuutou.Core
import Hikaru.Store.State
import Hikaru.Fuutou.Record
import Hikaru.Fuutou.Text (usage,space)
import qualified Hikaru.Store.Coordinator as Store
import Hikaru.Store.Sealed (readSealed,sealText)
import Hikaru.Store.Actions (Action(..))
import qualified Hikaru.Store.Actions as Actions
import qualified Hikaru.Store.Execute as Execute
import Hikaru.Sealed (Plain(..))
import qualified Hikaru.Store.Work as Work
import Data.Time.Clock.POSIX (getPOSIXTime)
import System.Directory (canonicalizePath,createDirectory,makeAbsolute,pathIsSymbolicLink,removeDirectory,removeFile)
import System.Posix.Files (getSymbolicLinkStatus,isRegularFile)
import System.Posix.Process (getProcessID)
import System.IO.Error (isAlreadyExistsError,isDoesNotExistError,tryIOError)
import System.Posix.Files (createLink,rename)
import System.FilePath ((</>),takeDirectory,takeFileName,takeExtension,normalise,dropTrailingPathSeparator)

loadAsked :: SealEnv -> IO Asked
loadAsked env = do
  directory <- Work.workDir (sealWork env)
  readState askedError (directory </> "asked.json") emptyAsked decodeAsked
saveAsked :: SealEnv -> Asked -> IO ()
saveAsked env = Work.saveAsked (sealWork env) . encodeAsked

plainSource :: String -> IO (FilePath,T.Text)
plainSource value=do
  let path=dropTrailingPathSeparator(normalise(value))
  when(takeExtension path==".b64")$stopEdit(concat["封をしたファイルは足せません: ",takeFileName path,"（平文を渡してください）"])
  text<-readUtf8 path
  when(T.null(T.dropWhile space text))(stopEdit "足す中身が空です。")
  pure(path,text)

joinedBody :: T.Text -> T.Text -> T.Text
joinedBody old addition = T.dropWhileEnd (=='\n') old <> "\n\n"
  <> T.dropAround (=='\n') addition <> "\n"

-- The commit, the progress and the removal of the source are separate writes.
-- What ties a retry to the attempt that stopped between them is a slip named
-- after the source (an independent submission may well read the same as what
-- already stands there, so the text of the record alone never decides). It is
-- kept beside the locks, not in the work directory: another conversation may
-- pick the same source up. The slip is written before the record, marked after
-- it, and removed only once the source is gone. It holds digests, the length
-- of the record as written, the target and the progress of the first attempt,
-- no prose. The source is named by its real path (a directory reached through
-- work directory under the path as given; a retry finds it there and takes it
-- over. It never looks in any other work directory.
data Appended = AddedNow | AlreadyThere deriving Eq
data Slip = Slip { slipWritten :: Bool, slipWhat, slipSource, slipTarget, slipBefore, slipAfter :: T.Text
                 , slipLength :: Maybe Int, slipDays :: DayTable }

-- | The slip, and where a slip from before may stand: in this work directory,
-- named after the path as given or after the real path (the older version
-- named it after the path it was handed, which may have been either).
slipPaths :: SealEnv -> FilePath -> IO (FilePath, [FilePath])
slipPaths env src = do
  real <- canonicalizePath src
  given <- makeAbsolute src
  directory <- Work.workDir (sealWork env)
  let name full = "append-" ++ T.unpack (T.take 12 (digestOf (T.pack full))) ++ ".json"
  pure (Store.storeLocks (sealStore env) </> name real, nub [directory </> name given, directory </> name real])

digestOf :: T.Text -> T.Text
digestOf text = T.pack (show (hash (TE.encodeUtf8 text) :: Digest SHA256))

slipError :: FilePath -> T.Text
slipError path = "ValueError: invalid slip of an unfinished append: " <> T.pack path

decodeSlip :: FilePath -> Value -> Either T.Text Slip
decodeSlip path value = do
  object <- case value of Object o -> Right (objectPairs o); _ -> bad
  let field key = case lookup key object of
        Just (String s) -> either (const bad) Right (pyStringToText s)
        _ -> bad
  written <- case lookup "written" object of Just (Bool b) -> Right b; _ -> bad
  size <- case lookup "length" object of
    Nothing -> Right Nothing
    Just (String s) | Right digits <- pyStringToText s, not (T.null digits), T.all isDigit digits -> Right (Just (read (T.unpack digits)))
    Just _ -> bad
  Slip written <$> field "what" <*> field "source" <*> field "target" <*> field "before" <*> field "after"
    <*> pure size <*> maybe bad (readDays (slipError path)) (lookup "days" object)
  where bad :: Either T.Text a
        bad = Left (slipError path)

writeSlip :: FilePath -> Slip -> IO ()
writeSlip path s = Store.writeJson False Nothing path (objectFromPairs (("written",Bool (slipWritten s)) :
  [(key,String (pyStringFromText (get s))) | (key,get)<-[("what",slipWhat),("source",slipSource),("target",slipTarget),("before",slipBefore),("after",slipAfter)]]
  ++ [("length",String (pyStringFromText (T.pack (show n)))) | Just n<-[slipLength s]]
  ++ [("days",writeDays (slipDays s))]))

-- | The source, taken away only as the text that went in: it is moved first
-- into a directory made for this attempt alone (beside it, so the move stays
-- on one file system; a new name every time, so nothing kept there before is
-- ever written over), then read. A file written to the same path meanwhile
-- stays where it was. Nothing is said when it went as submitted.
takeSource :: FilePath -> T.Text -> IO (Maybe String)
takeSource src addition = do
  aside <- ownDirectory (takeDirectory src)
  let taken = aside </> "稿"
  moved <- tryIOError (rename src taken)
  case moved of
    Left err | isDoesNotExistError err -> removeDirectory aside >> pure (Just (concat ["（",src," は、もうありませんでした）"]))
             | otherwise -> removeDirectory aside >> ioError err
    Right () -> do
      -- What was taken must be the draft itself. Anything else (put in its
      -- place after the check) stays where it is now, said by its full path.
      plain <- isRegularFile <$> getSymbolicLinkStatus taken
      now <- if plain then Just <$> readUtf8 taken else pure Nothing
      if not plain then pure (Just (concat ["（",src," は、足したあとで稿でないもの（リンクなど）に置き換わっていました。手をつけずに ",taken," に移してあります）"]))
      else if now == Just addition then Nothing <$ (removeFile taken >> removeDirectory aside) else do
        back <- tryIOError (createLink taken src)
        case back of
          Right () -> removeFile taken >> removeDirectory aside >> pure (Just (concat ["（",src," は、足したあとで書き換わっていたので、消さずに残しました）"]))
          Left err | isAlreadyExistsError err -> pure (Just (concat ["（",src," は、足したあとで書き換わり、また置かれていました。書き換わった稿は ",taken," に残しました）"]))
                   | otherwise -> ioError err

-- | A new directory no one else holds: created, never reused.
ownDirectory :: FilePath -> IO FilePath
ownDirectory parent = go (0 :: Int)
  where
    go n = do
      pid <- getProcessID
      clock <- getPOSIXTime
      let path = parent </> concat [".fuutou-",show pid,"-",show (floor (clock * 1000000) :: Integer),"-",show n]
      made <- tryIOError (createDirectory path)
      case made of
        Right () -> pure path
        Left err | isAlreadyExistsError err -> go (n + 1)
                 | otherwise -> ioError err

-- | Append once. The days are the progress this submission stands for; a retry
-- gets back those of the first attempt. Runs finish under the caller's lock,
-- then takes the source away and removes the slip. The source was read
-- before the locks: whoever held them may have submitted or rewritten it, so it
-- is read again under the target lock, right before anything is written.
appendOnce :: SealEnv -> String -> FilePath -> T.Text -> FilePath -> IO T.Text -> DayTable -> (DayTable -> IO ()) -> IO (Execute.Committed, Appended, Maybe String)
appendOnce env what src addition target initial days finish = do
  (path,legacies) <- slipPaths env src
  let load p = readState (slipError p) p Nothing (fmap Just . decodeSlip p)
      mine = digestOf addition
      slip = Slip False (T.pack what) mine (T.pack (takeFileName target)) "" "" Nothing days
      sameAttempt s = slipWhat s==slipWhat slip && slipSource s==mine && slipTarget s==slipTarget slip
      -- One attempt, written down twice (taken over midway): the same command,
      -- text, target, record before and after, and the same progress.
      sameSlip a b = (slipWhat a,slipSource a,slipTarget a,slipBefore a,slipAfter a)==(slipWhat b,slipSource b,slipTarget b,slipBefore b,slipAfter b)
                     && writeDays (slipDays a)==writeDays (slipDays b)
      keep why = stopEdit (concat [why,"\n",src," も控え（",path,"）も、そのまま残してあります。"])
  current <- load path
  older <- fmap concat (mapM (\p -> maybe [] (\s -> [(p,s)]) <$> load p) (filter (/=path) legacies))
  let found = [(path,s) | Just s<-[current]] ++ older
  known <- case found of
    (first,a):rest | (p,_):_ <- [x | x@(_,b)<-rest, not (sameSlip a b)] ->
      keep (concat ["同じ稿の、途中で止まった書き足しの控えが二つあり、食い違っています（",first," と ",p,"）。どちらが本当か、ここでは決められません。"])
    (_,a):_ -> pure (Just a)
    [] -> pure Nothing
  (receipt,how,stood) <- Store.withTargetLock (sealStore env) target $ \_ -> do
    -- A link as the source is refused before anything is written: taking it
    -- away would move the link, not the draft (a relative one then points
    -- nowhere). A directory reached through a link is fine.
    again <- readOptional "cannot read the source" src (readUtf8 src)
    unless (again==Just addition) $ stopEdit (concat ["足す前に、",src," が消えたか、書き換わりました（ほかのところで、もう足したのかもしれません）。何も足していません。"])
    linked <- pathIsSymbolicLink src
    when linked $ stopEdit (concat [src," はリンクです。稿のファイルそのものを渡してください（何も足していません。リンクも、その先の稿も、そのままです）。"])
    existing <- readOptional "cannot read record" target (readSealed target)
    let now = maybe "" digestOf existing
        -- In as written: the record is what the attempt left, or that with
        -- more appended after it (the first part still reads the same).
        landed s = now==slipAfter s || maybe False (\n -> maybe False ((==slipAfter s) . digestOf . T.take n) existing) (slipLength s)
        there s = (\receipt -> (receipt,AlreadyThere,slipDays s)) <$> Execute.readCommitted target
        add as = do
          old <- case existing of
            Just body -> Store.backup (sealStore env) target >> pure body
            Nothing -> initial
          let body = joinedBody old addition
              intent = slip {slipBefore=now,slipAfter=digestOf body,slipLength=Just (T.length body),slipDays=as}
          plan <- either (ioError . userError . T.unpack) pure (Actions.prepareWrite target (Plain body))
          writeSlip path intent
          receipt <- Execute.commit (sealStore env) plan
          writeSlip path intent {slipWritten=True}
          pure (receipt,AddedNow,as)
    case known of
      Just s | sameAttempt s ->
        -- Back to what stood before the attempt: it has to go in again.
        if now==slipBefore s then add (slipDays s)
        else if landed s then there s
        else keep (concat ["前の書き足しが途中で止まっていて、そのあと ",takeFileName target," がほかから書き換えられています。もう入っているかどうか、ここでは決められません。\n"
          ,"中を見て、入っていれば ",src," と控えを消して終わり、入っていなければ控えを消してから、もう一度。"])
      -- The same source path, another text: an earlier attempt with the text
      -- it had may already stand in the record. Only one that surely never
      -- went in gives way.
      Just s | slipWritten s || landed s || now/=slipBefore s ->
        keep (concat ["この稿の前の中身を書き足すのが途中で止まっています（記録に入ったか、入ったかもしれません。進捗はまだです）。いまの稿は、その中身と違います。\n"
          ,"前の分を済ませるなら、稿を前の中身に戻して、もう一度。いまの稿を別の書き足しとして出すなら、控えを消してから、もう一度。"])
      _ -> add days
  finish stood
  said <- takeSource src addition
  mapM_ removeFile ([path | isJust current || how==AddedNow] ++ map fst older)
  pure (receipt,how,said)

appendedText :: Appended -> String
appendedText AddedNow = "書き足しました: "
appendedText AlreadyThere = "もう書き足してありました（前の回が途中で止まった分。二度は足さず、残りだけ済ませました）: "

commandDiary :: SealEnv -> String -> String -> IO ()
commandDiary env date source=do
  day<-parseDay date
  (src,addition)<-plainSource source
  (target,mon,sun)<-weekFile(sealRecords env)day
  (receipt,how,said) <- withProgress env $ \progress -> do
    asked<-loadAsked env
    let key=show day
    state<-maybe (dayState env day) (pure . Just) (lookup key (askedDays asked))
    let advanced days=require (foldM (\p (k,cp)->fst <$> advanceDiary k cp p) progress days)
        standing=[(key,cp) | Just cp<-[state]]
    _<-advanced standing
    let (y,m,d)=toGregorian mon; (_,sm,sd)=toGregorian sun
        initial=T.pack(concat["# 一週間フレンズ　",show y,"年",show m,"月",show d,"日〜",show sm,"月",show sd,"日\n"])
    appendOnce env ("diary "++key) src addition target (pure initial) standing $ \days ->
      unless (null days) $ do
        next<-advanced days
        perform env [SaveProgress next]
        saveAsked env (foldl' (\a (k,cp)->rememberDiary k cp a) asked days)
  say env(concat["日記に",appendedText how,takeFileName target,maybe ("（"++takeFileName src++" は消しました）") id said])
  notifyCommitted env "ichifure" Actions.Diary receipt

-- CHUNK_HEAD findall's codepoint grammar; timestamps are stored literally,
-- without an extra calendar validity check. Whitespace in the short id is
-- forbidden, and the separating space is exactly ASCII U+0020.
chunkHeads :: String -> [(String,String)]
chunkHeads=scan
  where
    scan []=[]
    scan text@(_:rest)=case one text of Just(a,b,tail_)->(a,b):scan tail_;Nothing->scan rest
    one ('〔':rest)=do
      let (name,tail_)=span(not.space)rest
      guard (not (null name))
      after<-stripPrefix " " tail_
      let (time,end)=splitAt 19 after
      guard $ case time of
        [a,b,c,d,'-',e,f,'-',g,h,'T',i,j,':',k,l,':',m,n]->all pyIsDecimal[a,b,c,d,e,f,g,h,i,j,k,l,m,n]
        _->False
      more<-stripPrefix "〕" end <|> stripPrefix "+09:00〕" end
      pure(name,time,more)
    one _=Nothing

-- date when it falls on another one), its start being the tag's own. The same
-- tag quoted in the prose, in another heading or inside a fenced block refers
-- to another chunk. A heading that starts like one and is not is handed over
-- apart, for the caller to stop on.
readHeads :: T.Text -> [(String,String)]
readHeads = mapMaybe formalHead . headLines
oddHeads :: T.Text -> [T.Text]
oddHeads = filter (isNothing . formalHead) . headLines

formalHead :: T.Text -> Maybe (String,String)
formalHead line = do
  (start,rest) <- date =<< T.stripPrefix "## ひととき " (T.dropWhileEnd space line)
  end <- T.stripPrefix "〜" rest
  (_,marked) <- (date end >>= valid) <|> (clock end >>= valid)
  shown <- T.unpack <$> T.stripPrefix " " marked
  (name,time) <- listToMaybe (chunkHeads shown)
  guard (shown `elem` ["〔"++name++" "++time++zone++"〕" | zone<-["","+09:00"]])
  guard (T.unpack start==take 5 (drop 5 time)++" "++take 5 (drop 11 time))
  pure (name,time)
  where
    date = shaped "00-00 00:00"
    clock = shaped "00:00"
    shaped form text = let (piece,rest)=T.splitAt (T.length form) text
                       in (piece,rest) <$ guard (T.map (\c->if isDigit c then '0' else c) piece==form)
    valid found@(piece,_) = found <$ guard (case map (read . T.unpack) (T.split (`elem` ("- :"::String)) piece) :: [Int] of
      [m,d,h,mi] -> isJust (fromGregorianValid 2000 (fromIntegral m) d) && h<24 && mi<60
      [h,mi] -> h<24 && mi<60
      _ -> False)

-- carries a conversation tag. A fence closes on its own character, at least as
-- long as it opened.
headLines :: T.Text -> [T.Text]
headLines = go Nothing . T.lines
  where
    go _ [] = []
    go open (line:rest) = case (open, fence (T.stripStart line)) of
      (Nothing, Just (mark,size,_)) -> go (Just (mark,size)) rest
      (Just (mark,size), Just (other,long,True)) | mark == other, long >= size -> go Nothing rest
      (Just _, _) -> go open rest
      (Nothing, Nothing) -> [line | heading line] ++ go open rest
    -- Up to three spaces before it still make a heading (four make a code block).
    heading line = case T.stripPrefix "##" (T.dropWhile (==' ') line) of
      Just rest | T.length (T.takeWhile (==' ') line) <= 3, not ("#" `T.isPrefixOf` rest), Just title <- T.stripPrefix "ひととき" (T.dropWhile space rest) ->
        maybe False (space . fst) (T.uncons title) || not (null (chunkHeads (T.unpack title)))
      _ -> False
    fence line = case T.uncons line of
      Just (mark,_) | mark `elem` ("`~"::String), (run,after) <- T.span (==mark) line, T.length run >= 3 ->
        Just (mark,T.length run,T.all space after)
      _ -> Nothing

-- | The house day (it turns at five in the morning) a heading's time falls on.
headDay :: String -> Maybe Day
headDay time = localDay . addLocalTime (-5*3600) <$> parseTimeM False defaultTimeLocale "%Y-%m-%dT%H:%M:%S" time

commandRead :: SealEnv -> String -> String -> IO ()
commandRead env date source=do
  day<-parseDay date
  (src,addition)<-plainSource source
  let found=readHeads addition
      odd_=oddHeads addition
  unless(null odd_)$stopEdit(concat["ひとときの見出しの形が違います（## ひととき 01-01 09:00〜10:00 〔abc 2000-01-01T09:00:00〕。始まりは、うしろの時刻と同じ）: ",T.unpack(T.intercalate "、" odd_),"\n止めました（ファイルは残してあります）。"])
  when(null found)$stopEdit "ひとときの見出し（## ひととき 01-01 09:00〜10:00 〔abc 2000-01-01T09:00:00〕）が一つもありません。\nどのひとときを読んだか記せないので止めました（ファイルは残してあります）。"
  let elsewhere=[time | (_,time)<-found,headDay time/=Just day]
  unless(null elsewhere)$stopEdit(concat["見出しの時刻が ",date," のものではありません: ",intercalate "、" elsewhere,"。止めました（日付か見出しを直して。ファイルは残してあります）。"])
  sessions<-loadSessions(sealStore env)
  let (ids,unknown)=sessionsForRead sessions found
  unless(S.null unknown)$stopEdit(concat["会話の短い名が .sessions.json にありません: ",intercalate "、"(S.toAscList unknown),"。止めました（ファイルは残してあります）。"])
  let target=recordAnalysis(sealRecords env) </> show day++".read.md.b64"
  (how,said) <- withProgress env $ \progress -> do
    let initial=do
          makeDirectory(recordAnalysis(sealRecords env))
          let(y,m,d)=toGregorian day
          pure(T.pack(concat["# ",show y,"年",show m,"月",show d,"日（5時〜翌4時59分）\n\n",
            "ここに書くのは、わたしが原文を読んで判断したこと（第二段階）。しるしと数字（第一段階）は同じ日付の .mark.json にある。\n",
            "ひとときの見出しは「## ひととき 01-01 09:00〜10:00 〔abc 2000-01-01T09:00:00〕」（会話の短い名と開始時刻。完全な ID は .sessions.json で引ける）。\n",
            "一度書いた判断は消さない。あとで変わったら、その下に日付をつけて続ける。ユーザーが会話の中で言ってくれたことも、その箇所の下に「ふ（日付）」として続ける。\n"]))
    (\(_,h,s) -> (h,s)) <$> appendOnce env ("read "++show day) src addition target initial []
      (const (perform env [SaveProgress (appendRead (S.toAscList (ids `S.difference` progressReadIds progress)) progress)]))
  say env(concat[appendedText how,takeFileName target,maybe ("（"++takeFileName src++" は消しました）") id said,"。読んだひととき ",show(S.size ids)," を進捗に書き留めました。"])
  -- Reread notice (not in the Python baseline): after everything is committed.
  case rereadReport (T.unpack addition) of
    []->pure()
    notes->say env(intercalate "\n" notes)

-- seal.py read DATE FILE --check: the same notice, without committing anything.
commandReadCheck :: SealEnv -> String -> String -> IO ()
commandReadCheck env date source=do
  _<-parseDay date
  (_,addition)<-plainSource source
  case rereadReport (T.unpack addition) of
    []->say env "読み直し：判が一つもありません。（--check なので、足していません）"
    notes->say env(concat[intercalate "\n" notes,"\n（--check なので、足していません。ファイルもそのまま）"])

commandDone :: SealEnv -> String -> [String] -> IO ()
commandDone env what days=do
  asked<-loadAsked env
  case what of
    "yuugao"->case askedLast asked of
      Nothing->stopEdit "先に `.tools/bin/fuutou status` を。status が見せた範囲を見終わった、と記すためのものです。"
      Just Nothing->say env "まだ何も保存されていないので、記すことがありません。"
      Just (Just last_)->do
        time<-humanTime last_
        went<-updateProgress env (advanceIndex last_)
        if went then say env(concat["夕顔を見たところを進捗に書き留めました（",time," まで）。"])
        else say env "夕顔は、もうそこまで（か、その先まで）見たことになっています。"
    "shiori"->do
      progress<-loadProgress env
      lag<-require (diaryBehind progress)
      if null days then
        if null lag then say env "しおりは、もう日記に追いついています。"
        else stopEdit(concat["どの日の分をしおりに移したかを、日付で：`.tools/bin/fuutou done shiori ",intercalate " " lag,"`\n（移した日だけを書く。その日の日記の節は `.tools/bin/fuutou show ichifure:YYYY-MM-DD` で読める）"])
      else do
        forM_ days parseDay
        let seen=askedDiary asked
            missing=filter (`notElem` map fst seen) days
        unless(null missing)$stopEdit(concat["この会話は、その日の日記をまだ見ていません（か、日記がまだです）: ",intercalate "、" missing,"。\n先に `.tools/bin/fuutou status`（しおりがまだの日が出る）か、その日の `.tools/bin/fuutou diary` を。"])
        went<-updateProgress env (advanceShiori [(key,cp) | key<-days, Just cp<-[lookup key seen]])
        let left=filter(`notElem`days)lag
        say env(concat[if null went then "その日の分は、もう記してあります。" else concat["しおりに移したところを進捗に書き留めました：",intercalate "、" went],
           if null left then "" else concat["（しおりがまだの日が残っています：",intercalate "、" left,"）"]])
    "index"->stopEdit "index は、いまは yuugao です。何もしていません。"
    _->stopEdit(concat["done のあとは yuugao か shiori を。\n",usage])

commandStatus :: SealEnv -> IO ()
commandStatus env=do
  days<-timeMachineDays(sealRecords env)
  entries<-forM days $ \day->do state<-dayState env day; pure (show day,state)
  let states=[(key,cp) | (key,Just cp)<-entries]
      lastPath=recordTimeMachine(sealRecords env) </> ".last"
  last_<-maybe "" (T.dropAround space) <$> readOptional "cannot read last timestamp" lastPath (readUtf8 lastPath)
  progress<-loadProgress env
  let diary=progressDiary progress
  let fresh=[key | (key,_)<-states, key `notElem` map fst diary]
  more<-require $ filterM (\(_,previous,current)->behind (Just previous) current)
    [(key,previous,current) | (key,current)<-states, Just previous<-[lookup key diary]]
  moreLabels<-forM more $ \(key,previous,_)->do
    time<-humanTime (checkpointTime previous)
    pure (concat [key,"（",time," より後の発話）"])
  lag<-require (diaryBehind progress)
  let seen=progressSeen progress
  end<-require (if T.null last_ then Right Nothing else Just <$> stamp last_)
  rangeText<-case end of
    Nothing->pure []
    Just latest->do
      newRange<-require (maybe (Right True) (`rawBefore` latest) seen)
      if not newRange then pure [] else do
        first<-maybe (pure "はじめ") humanTime seen
        lastTime<-humanTime latest
        pure[concat["夕顔がまだの範囲：",first," 〜 ",lastTime,"（タイムマシンに保存した発話のうち、夕顔で見ていないところ。見終わったら .tools/bin/fuutou done yuugao）"]]
  (results,_)<-allChunks env
  now<-markNow(sealMark env)
  readIds<-readMarkIds progress
  let unread=filter (\r->isClosed now r && analysisId r `S.notMember` readIds) results
      unreadLines=[concat["  ・",chunkTitle r,chunkTag r] | r<-unread]
      still=filter (not.isClosed now) results
      stillTitles=map chunkTitle still
  let out=[concat["日記がまだの日：",intercalate "、" fresh]|not(null fresh)]++
        (if null more then [] else[concat["日記に足す分がある日：",intercalate "、" moreLabels],"  （日記を書いたあとで、その日のファイルに会話が足された。足された分を読んで、同じ日の「（つづき）」の節を書く）"])++
        (if null lag then [] else[concat["しおりがまだの日：",intercalate "、" lag],"  （日記は書いた。その日の節の「問いたいこと」「候補」をしおりへ。節は .tools/bin/fuutou show ichifure:その日 で読める。移したら .tools/bin/fuutou done shiori 移した日…）"])++rangeText++
        (if null unread then [] else concat["まだ分析していないひととき：",show(length unread),"（.tools/bin/fuutou mark でしるしをつけ、読んだら .tools/bin/fuutou read で記す）"]:unreadLines)
      finished=(if null out then ["全部済んでいます。"]else out)++[concat["まだ開いているひととき（次回に）：",intercalate "、" stillTitles]|not(null still)]
  saveAsked env (statusAsked end states diary)
  say env(intercalate "\n" finished)

allChunks :: SealEnv -> IO ([LiveAnalysis],[Repetition])
allChunks env=do
  days<-timeMachineDays(sealRecords env)
  case days of
    []->pure([],[])
    first:_->do
      let mark=sealMark env
      msgs<-loadMessages mark first(last days)
      let human=filter ((==HumanSpeaker).messageSpeaker) msgs
          claude=filter ((==Claude).messageSpeaker) msgs
      now<-markNow mark
      rep<-requireMark(repeats now defaultRepeatOptions claude)
      table<-markLoadSessions mark
      blocks<-requireMark(Parse.chunks (Right (4*3600)) msgs)
      result<-traverse (analyzeWithSessions mark 0 human rep table) blocks
      pure(result,rep)

dayState :: SealEnv -> Day -> IO (Maybe Checkpoint)
dayState env day=do
  let path=recordTimeMachine(sealRecords env) </> show day++".md.b64"
  body<-readOptional "cannot read time machine record" path (readSealed path)
  case body of
    Nothing -> pure Nothing
    Just text -> do
      msgs<-requireMark(Parse.parse text(Just day))
      case msgs of
        []->pure Nothing
        first:rest->do
          let latest=foldl' (\previous msg->max previous (messageTime msg)) (messageTime first) rest
          Just <$> require (checkpoint (Syntax.stamp latest) (length msgs))

isClosed :: LocalTime -> Analysis m q s -> Bool
isClosed now result=diffLocalTime now (analysisEnd result)>=4*3600

chunkTitle :: Analysis m q s -> String
chunkTitle result=
  let start=analysisStart result;end=analysisEnd result
      format fmt=formatTime defaultTimeLocale fmt
  in concat["ひととき ",format "%m-%d %H:%M" start,"〜",format(if localDay start==localDay end then "%H:%M" else "%m-%d %H:%M")end]

chunkTag :: Analysis m q s -> String
chunkTag result=T.unpack (" " <> Render.tag result)

commandMark :: SealEnv -> [String] -> IO ()
commandMark env args=do
  let days=filter dayLike(drop 1 args)
  page<-pageArg args Nothing
  (res,rep)<-allChunks env
  if null res then say env "タイムマシンの記録がありません。" else do
    now<-markNow(sealMark env)
    let done=filter(isClosed now)res
    (pick,still,header)<-case days of
      dayText:_->do
        day<-houseDayNamed <$> parseDay dayText
        let open=filter(not.isClosed now)(filter((==day).analysisDay)res)
        let chosen=filter((==day).analysisDay)done;(y,m,d)=toGregorian(houseDayDate day)
        pure(chosen,open,concat[show y,"年",show m,"月",show d,"日（5時〜翌4時59分）に始まったひととき：",show(length chosen)])
      []->do
        progress<-loadProgress env
        ids<-readMarkIds progress
        let chosen=filter ((`S.notMember` ids).analysisId) done
            open=filter (not.isClosed now) res
        pure(chosen,open,concat["まだ読んでいないひととき：",show(length chosen)])
    note<-if null still then pure "" else do
      let titles=map chunkTitle still
      pure(concat["\nまだ開いているひととき（最後の発話から 4 時間たっていない。次回に）：",intercalate "、" titles])
    if null pick then say env(concat[if null days then "まだ読んでいないひとときはありません。" else "その日に始まった、閉じたひとときがありません。",note]) else do
      let byDay=S.toAscList(S.fromList(map analysisDay pick))
      savedHeader<-case page of
        Nothing->do
          saved<-forM byDay$ \day->do
            let directory=recordAnalysis(sealRecords env);target=directory </> show day++".mark.json.b64"
            Store.withTargetLock(sealStore env)target$ \_->do
              -- pathlib.mkdir(exist_ok=True), without creating parents.
              makeDirectory directory
              Store.backup(sealStore env)target
              let text=Json.toJson(filter((==day).analysisDay)done)
              sealed <- sealText target text
              perform env [WriteRecord target sealed]
            pure(takeFileName target)
          pure(concat[header,"（数字としるしは ",intercalate "、" saved," に保存した）"])
        Just _->pure(concat[header,"（--page なので保存はしていない）"])
      let titles=[concat["  ・",chunkTitle r,chunkTag r] | r<-pick]
      let heading=concat[savedHeader,note,"\n",intercalate "\n" titles,
            "\n読んで書いたものを fuutou read で足す日（ひとときの属する日＝始まった時刻の日。朝 5 時切りなので、未明に始まったひとときは前の日）：",
            intercalate "、"[concat[show day,"（",show(length(filter((==day).analysisDay)pick))," ひととき）"]|day<-byDay],"\n\n"]
      renderNow<-if null rep then pure now else markNow(sealMark env)
      body<-T.unpack <$> requireMark(Render.render renderNow pick rep defaultRepeatOptions)
      let chosenPage=case page of Just n | n/=0->n;_->1
      showPageText env (T.pack (concat[heading,body])) chosenPage
