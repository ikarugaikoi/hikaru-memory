-- | hikaru-misekechi：Python の道具（_misekechi.py）が、夕顔の直しの読み方を核に聞くための口。
-- 匿名の管だけで話す。引数も環境変数も読まず、ファイルも開かず、標準エラーにも何も書かない。
-- 一つの頼みは「長さ（4 バイト、上の桁が先）＋厳密な UTF-8 の JSON 一つ」。答えも同じ形で、頼んだ順に返す。
-- 標準入力が頼みの切れ目で終われば、静かに終わる。途中で切れたら、何も返さずに 3 で終わる。
-- 答えを作る途中で思わぬことが起きたら、何も書かずに、そのまま落ちる（呼ぶ側は、切れたと分かって止まる）。
module Main (main) where

import Control.Exception (evaluate)
import Data.Bits (shiftL, shiftR, (.&.), (.|.))
import qualified Data.ByteString as B
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Hikaru.Compat.Json (decodeJson, pyStringToText)
import Hikaru.Compat.Render (dumpJson)
import Hikaru.Memory.Correction.Wire (State, start, step)
import System.Exit (ExitCode(ExitFailure), exitSuccess, exitWith)
import System.IO (BufferMode(BlockBuffering), hFlush, hSetBinaryMode, hSetBuffering, stdin, stdout)

-- 一つの頼みの上限。夕顔も、一日の原文も、これよりずっと小さい。
limit :: Int
limit = 256 * 1024 * 1024

main :: IO ()
main = do
  mapM_ (`hSetBinaryMode` True) [stdin, stdout]
  hSetBuffering stdout (BlockBuffering Nothing)
  loop start

loop :: State -> IO ()
loop state = do
  header <- B.hGet stdin 4
  case B.unpack header of
    [] -> exitSuccess
    [a,b,c,d] -> do
      let size = foldl (\n byte -> (n `shiftL` 8) .|. fromIntegral byte) 0 [a,b,c,d] :: Int
      if size > limit then exitWith (ExitFailure 3) else do
        body <- B.hGet stdin size
        if B.length body /= size then exitWith (ExitFailure 3) else do
          let (next,reply) = respond state body
          -- 答えは、書く前に最後まで作る。半分だけの答えは出さない。
          bytes <- evaluate reply
          if B.length bytes > limit then exitWith (ExitFailure 3) else do
            B.hPut stdout (frame bytes)
            hFlush stdout
            loop next
    _ -> exitWith (ExitFailure 3)

frame :: B.ByteString -> B.ByteString
frame body = B.pack [fromIntegral ((B.length body `shiftR` s) .&. 255) | s <- [24,16,8,0]] <> body

respond :: State -> B.ByteString -> (State,B.ByteString)
respond state body = case TE.decodeUtf8' body of
  Left _ -> (state,failure "bad_utf8")
  Right source -> case decodeJson source of
    Left _ -> (state,failure "bad_json")
    Right request -> let (next,reply) = step state request in (next,encode reply)
  where
    -- ふつうは字をそのまま。対にならない代用符号があるときだけ、全部を \u で書く（どちらも厳密な UTF-8）。
    encode value = case pyStringToText (dumpJson False Nothing False value) of
      Right plain -> TE.encodeUtf8 plain
      Left _ -> either (const (error "an ASCII dump is always text")) TE.encodeUtf8 (pyStringToText (dumpJson True Nothing False value))
    failure code = TE.encodeUtf8 (T.pack ("{\"error\": \"" ++ code ++ "\"}"))
