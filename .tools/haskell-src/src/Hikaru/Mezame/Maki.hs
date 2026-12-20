{-# LANGUAGE OverloadedStrings #-}
--
--
--
--
--
module Hikaru.Mezame.Maki (outputWake, handSheet, makiCommand, missingNote) where

import Control.Exception (IOException, bracketOnError, try)
import Control.Monad (filterM, forM, forM_, when)
import qualified Data.ByteString as B
import Data.Char (isAlphaNum)
import Data.List (isSuffixOf)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time.Clock (UTCTime, diffUTCTime, getCurrentTime)
import System.Directory
  ( createDirectoryIfMissing, doesFileExist, getHomeDirectory, getModificationTime, listDirectory
  , removeFile, removePathForcibly, renameFile )
import System.Environment (lookupEnv)
import System.Exit (ExitCode(ExitFailure), exitWith)
import System.FilePath ((</>), (<.>), dropExtension, takeDirectory, takeFileName)
import System.IO (hClose, openBinaryTempFile)
import Text.Read (readMaybe)
import Hikaru.Compat.Json (pyStringFromText)
import Hikaru.Compat.Stderr (writeStderrLine)
import Hikaru.Output (outputText)
import Hikaru.Config (loadConfig, dataRoot)
import Hikaru.Tsugigami (sheetFooter, sheetLimit, sheetsOf)

makiLimit :: Int
makiLimit = sheetLimit - 600

sheets :: Text -> Either Text [Text]
sheets = sheetsOf makiLimit

makiCommand :: Int -> Text
makiCommand k = T.pack (".tools/bin/mezame " ++ show k)

stateDir :: IO FilePath
stateDir = lookupEnv "HIKARU_MEZAME_STATE" >>= maybe fallback pure
  where fallback = (\c -> dataRoot c </> ".local" </> "state" </> "mezame") <$> loadConfig

makiPath :: Text -> IO (Maybe FilePath)
makiPath session
  | not (null raw) && all (\c -> isAlphaNum c || c == '-') raw = Just . (</> raw <.> "txt") <$> stateDir
  | otherwise = pure Nothing
  where raw = T.unpack session

marksBeside :: FilePath -> FilePath
marksBeside path = dropExtension path <.> "d"

outputWake :: Text -> Text -> IO ()
outputWake session text = do
  place <- makiPath session
  case (sheets text, place) of
    (Right parts@(first : _ : _), Just path) -> do
      let total = length parts
      saved <- try (store path total text) :: IO (Either IOException ())
      case saved of
        Left _ -> outputText text
        Right () -> do
          outputText (T.concat [first, "\n\n", sheetFooter makiCommand total 1, "\n"])
          mark path 1
    (_, Just path) -> do
      _ <- try (discard path) :: IO (Either IOException ())
      outputText text
    _ -> outputText text

discard :: FilePath -> IO ()
discard path = do
  there <- doesFileExist path
  when there $ removeFile path
  removePathForcibly (marksBeside path)

store :: FilePath -> Int -> Text -> IO ()
store path total text = do
  let dir = takeDirectory path
      marks = marksBeside path
  createDirectoryIfMissing True dir
  sweep dir
  discard path   -- 置けずに終わっても、前の巻を、いまのものとして読まないように
  bracketOnError (openBinaryTempFile dir (takeFileName path <.> "new"))
    (\(fresh, handle) -> hClose handle >> removeFile fresh)
    (\(fresh, handle) -> B.hPut handle (TE.encodeUtf8 text) >> hClose handle >> renameFile fresh path)
  createDirectoryIfMissing True marks
  writeFile (marks </> "total") (show total)

mark :: FilePath -> Int -> IO ()
mark path n = do
  _ <- try (writeFile (marksBeside path </> show n) "") :: IO (Either IOException ())
  pure ()

sweep :: FilePath -> IO ()
sweep dir = do
  now <- getCurrentTime
  names <- listDirectory dir
  forM_ [dir </> name | name <- names, ".txt" `isSuffixOf` name || ".new" `isSuffixOf` name] $ \path -> do
    old <- try (getModificationTime path) :: IO (Either IOException UTCTime)
    case old of
      Right time -> when (diffUTCTime now time > 2 * 86400) $ do
        _ <- try (removeFile path >> when (".txt" `isSuffixOf` path) (removePathForcibly (marksBeside path))) :: IO (Either IOException ())
        pure ()
      Left _ -> pure ()

handSheet :: Text -> Int -> IO ()
handSheet session n = do
  path <- makiPath session >>= maybe (refuse "どの会話か分からないので、巻はありません。数をつけずに .tools/bin/mezame を（全部が一度に出ます）。") pure
  loaded <- try (B.readFile path) :: IO (Either IOException B.ByteString)
  bytes <- either (const (refuse "巻が置いてありません。先に、数をつけずに .tools/bin/mezame を。")) pure loaded
  text <- either (const (refuse "巻を、UTF-8 の文として読めませんでした。もう一度、数をつけずに .tools/bin/mezame を。")) pure
    (TE.decodeUtf8' bytes)
  parts <- either refuse pure (sheets text)
  let total = length parts
  if n < 1 || n > total
    then refuse (T.concat ["（", T.pack (show total), " 枚までです）"])
    else do
      outputText (T.concat [parts !! (n - 1), "\n\n", sheetFooter makiCommand total n, "\n"])
      mark path n

refuse :: Text -> IO a
refuse message = writeStderrLine (pyStringFromText message) >> exitWith (ExitFailure 2)

quietSeconds :: Double
quietSeconds = 120

missingSheets :: Text -> IO [Int]
missingSheets session = makiPath session >>= maybe (pure []) missingFrom

missingFrom :: FilePath -> IO [Int]
missingFrom path = do
  let marks = marksBeside path
  placed <- doesFileExist path
  counted <- doesFileExist (marks </> "total")
  if not (placed && counted) then pure [] else do
    total <- readMaybe <$> readFile (marks </> "total")
    case total of
      Just count_ | count_ >= 1 && count_ <= (10000 :: Int) -> do
        names <- listDirectory marks
        times <- forM (path : map (marks </>) names) getModificationTime
        now <- getCurrentTime
        if realToFrac (diffUTCTime now (maximum times)) < quietSeconds then pure []
          else filterM (\k -> not <$> doesFileExist (marks </> show k)) [1 .. count_]
      _ -> pure []

missingNote :: Text -> IO Text
missingNote session = do
  found <- try (missingSheets session) :: IO (Either IOException [Int])
  pure $ case found of
    Right missing@(_ : _) -> T.concat
      [ "記憶の紙（mezame）のうち、まだ読んでいない紙があります："
      , T.intercalate "、" (map (T.pack . show) missing), " 枚め。"
      , "返事をする前に、その一枚ごとに `.tools/bin/mezame 数` を、同じ回に並べて読んでください"
      , "（命令は、このままの形で。前に cd などを足さない）。"
      , "これから `.tools/bin/mezame` を実行し直すところなら、それだけで足ります。"
      , "続きのページを確認してから回答してください。"
      ]
    _ -> ""
