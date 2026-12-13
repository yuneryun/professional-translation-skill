@echo off
chcp 65001 >nul
REM ============================================================
REM  PaddleOCR-VL-1.8-0.9B 本地 OCR 服务（llama.cpp + Vulkan）
REM  依赖：
REM    1. llama.cpp Windows 构建（含 ggml-vulkan.dll / llama-server.exe）
REM       下载：https://github.com/ggml-org/llama.cpp/releases  (win-vulkan-x64)
REM    2. 两个 GGUF：
REM       https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF
REM       - PaddleOCR-VL-1.8-GGUF.gguf          (~936 MB, 语言主干)
REM       - PaddleOCR-VL-1.8-GGUF-mmproj.gguf   (~882 MB, 视觉编码器)
REM  自定义路径：设环境变量 LLAMA_CPP_DIR / PADDLEOCR_VL_MODEL_DIR
REM ============================================================
setlocal
if not defined LLAMA_CPP_DIR set "LLAMA_CPP_DIR=%LOCALAPPDATA%\llamacpp"
if not defined PADDLEOCR_VL_MODEL_DIR set "PADDLEOCR_VL_MODEL_DIR=%USERPROFILE%\.cache\paddleocr-vl"

set MODEL=%PADDLEOCR_VL_MODEL_DIR%\PaddleOCR-VL-1.8-GGUF.gguf
set MMPROJ=%PADDLEOCR_VL_MODEL_DIR%\PaddleOCR-VL-1.8-GGUF-mmproj.gguf
if not exist "%MODEL%"  (echo [错误] 找不到模型：%MODEL% &  exit /b 1)
if not exist "%MMPROJ%" (echo [错误] 找不到 mmproj：%MMPROJ% & exit /b 1)

REM ---- 关键参数，不要随意改 ----
REM  --special                                    让模型能吐出真正的结束符
REM  --override-kv eos_token_id=100272            真正的 EOS 是 <|end_of_sentence|> 而非 </s>
REM  --image-max-tokens 4096                      一页可容纳约 1272 token 以上
REM  -ngl 99                                     全部层放 GPU（AMD 走 Vulkan）
"%LLAMA_CPP_DIR%\llama-server.exe" ^
  --model  "%MODEL%" ^
  --mmproj "%MMPROJ%" ^
  --alias  PaddleOCR-VL-1.8-0.9B ^
  -ngl 99 --image-max-tokens 4096 ^
  --host 127.0.0.1 --port 8118 ^
  -c 16384 --parallel 1 ^
  --special ^
  --override-kv tokenizer.ggml.eos_token_id=int:100272
