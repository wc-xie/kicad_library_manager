# Development · 开发

[English overview](../README.md) · [中文介绍](../README.zh-CN.md)

Use Python 3.12 and [uv](https://docs.astral.sh/uv/) from the repository root.
使用 Python 3.12 和 [uv](https://docs.astral.sh/uv/)，在仓库根目录执行以下命令。

## Run · 运行

```sh
uv venv --python 3.12 .venv
uv pip install -r requirements.txt
uv run --no-project python main.py
```

## Offline tests · 离线测试

```sh
uv run --no-project python -m unittest discover -v
```

## Build · 构建

```sh
uv pip install "pyinstaller>=6.11,<7"
uv run --no-project python -m PyInstaller "KiCad Library Manager.spec"
```

Build on the target OS. Keep the entire Windows output folder together.
在目标系统上构建。Windows 分发时请保留完整输出目录。

| Platform / 平台 | Output / 输出 |
| --- | --- |
| macOS | `dist/KiCad Library Manager.app` |
| Windows x64 | `dist/KiCad Library Manager/` |

[Windows workflow / Windows 构建流程](../.github/workflows/windows.yml) · [easyeda2kicad license / 依赖许可 (AGPL-3.0)](https://github.com/uPesy/easyeda2kicad.py/blob/master/LICENSE)
