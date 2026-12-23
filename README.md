# KiCad Library Manager 1.2.0

## 多来源检索和增量导入

macOS Apple Silicon 和 Windows x64 均提供 ZIP 便携包。在 Windows 解压整个目录后运行 `KiCad Library Manager.exe`。首次启动请在 **Settings…** 选择库根目录并保存。现有的配置继续生效。默认使用主目录中的 `Documents/KiCad Library`。

1. **Find CAD…**（⌘⇧F 或 Ctrl+Shift+F）列出缺少符号、封装或 STEP 的记录。可从主表多选后用右键限定范围，也可从 **Batch Update… → Find CAD by MPN…** 进入。
2. 点选缺项或输入型号、厂商、关键词。**SnapEDA ↗** 和 **Ultra Librarian ↗** 会在系统浏览器中打开供应商检索，按网站提示登录或验证并下载 KiCad 6+ 的 ZIP 或 STEP。管理器无需两家 API key，不读取账号、Cookie 或浏览器历史。**Search JLCPCB** 在应用内显示型号、厂商、封装等结果，双击可暂存 EasyEDA 资源。
3. 启用 **Watch new files in Downloads** 后，窗口打开期间会在本机检查下载目录里新出现且已稳定的 ZIP 和 CAD 文件。也可直接拖入多个文件、用 **Add files…** 选取文件、用 **Scan folder…** 扫描一层目录，或用 **Saved ZIPs** 重查库内 `source` 目录。云端文件须先在本机可读。支持 `.kicad_sym`、`.kicad_mod`、`.step`、`.stp` 和含有这些文件的 ZIP。请将包含多个独立型号的包拆分后导入。
4. **Match missing parts online…** 经确认后会把范围内缺件记录的立创编号或型号交给 JLCPCB / EasyEDA 检索。只有唯一精确匹配才自动暂存。可从两个供应商的下载文件继续补齐同一型号。不会自动向两家网站批量发请求。
5. 在 **Import review** 核对目标、来源、封装和引脚。选择右侧各类资源或跳过，使用 **Set target** 将别名对应至已有 MPN。多个候选需要人工选择。只有缺项允许勾选，批量扫描不默认导入未知型号。符号和封装为简化图，STEP 为可拖动的边线预览。引脚与焊盘编号冲突时拒绝组合，请在 KiCad 再核对几何尺寸和方向。
6. 点击 **Add selected** 后才写入。写入前重新扫描，排他创建文件。停止后保留已成功的项目，失败原因见 **Details**。保留已有符号库、封装、模型和 `metadata.json`，不会自动改动已有封装的模型引用。

新增封装与 STEP 写入 `<库名>.pretty` 和 `3dmodels`。新符号写入 `EasyEDA-Updates/<库名>/CAD-*.kicad_sym`，需要在 KiCad 符号库表中单独注册。该目录中的 `sources-*.json` 保存每个新增资源的来源、文件名和输入摘要，鼠标悬停主表 Source 列可查看来源。开启 ZIP 存档时原包会用带内容摘要的文件名另存到 `source`。单独的 EasyEDA 编辑器仍可在用户明确勾选并确认后替换资料或文件。

使用 Python 3.12 和 PySide6 开发。通过 [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) 1.0.1 转换符号和封装，下载 STEP 模型。单件 LCSC 检索提交输入的编号给 EasyEDA 和 JLCPCB，下载 3D 时另向 EasyEDA 请求对应模型。预览直接使用本次查询的 CAD 数据。

## 在软件内使用

1. 打开 **Settings…**，核对库根目录、库名和 KiCad 路径变量。使用默认配置时，应在 KiCad 中将 `KLM_ROOT` 指向库根目录，并将符号库和封装库都注册为 `MyLibrary`。
2. 点击 **EasyEDA…** 或在 macOS 按 **⌘L**。输入 `C2040`、`c2040` 或 `2040` 后按回车。若主窗口筛选框已有料号，打开 EasyEDA 时会自动检索。
3. 确认型号、厂商、封装和描述。若有数据手册，可点击 **Datasheet** 打开。双击任一预览可放大。新元件默认勾选全部可用资源，按需取消勾选后点击 **Import**。
4. 更新已有元件时，右键选择 **Update from EasyEDA…**。默认只同步资料，保留本地库名、引脚、图形、封装、模型及分组和项目。空白远程字段不会清除已有值。若需要更换符号、封装或 STEP，请明确勾选并在确认框中核对变更。
5. 仅下载 STEP 时，如需同步修改已有封装中的模型引用，勾选 **Link STEP to the existing footprint**。多个模型引用需在 KiCad 中手动选择。单独下载封装或模型也可通过编号再次查找，稍后补齐其他文件。

库文件沿用原有布局。符号加入 `<库名>.kicad_sym`，封装存于 `<库名>.pretty/<元件名>.kicad_mod`，模型存于 `3dmodels/<元件名>.step`。来源和无符号元件的资料存于 `metadata.json`。转换器按原始输出保留 KiCad 可读取的旧式 module 封装语法。

没有可用模型时，3D 选项会禁用。若 STEP 下载失败，本次所选内容不会写入，可以取消勾选 3D 后重试。写入时会暂存并校验文件，替换失败会尝试恢复旧文件。请勿在其他程序中同时编辑同一库。设计投板前仍需根据原厂手册核对引脚、焊盘和模型方向。

## 批量更新

1. 点击工具栏的 **Batch Update…**（macOS 快捷键 **⌘⇧L**）检查整个库。要缩小范围，可在表格中多选元件，右键选择 **Batch Update Selected…**。
2. 按需勾选元件资料、分类、符号、封装和 STEP，点击 **Preview changes**。软件从符号、元数据和独立封装中读取立创编号，同一编号只查一次。没有编号的元件会跳过，可先在编辑窗口中填写。预览不会写入库。
3. 单击列表行核对远程型号、拟添加的字段和提示。取消不需要的行，点击 **Add selected**。**Stop** 会停止后续任务并保留已完成的新增内容。网络或转换失败时可用 **Check again** 重试。
4. 左侧 **Categories** 依次参考供应商分类、元件描述、已有分组和位号等信息。自动分类独立于手工分组和项目。

批量操作只补缺，保留本地非空资料和已有文件。应用前会重新扫描库并核对编号。即便预览后出现同名文件，也不会覆盖。

- 厂商、封装规格、描述、数据手册和供应商分类保存在 `EasyEDA-Updates/<库名>/batch-*.json`。管理器在读取时合并这些资料，KiCad 中的原符号属性保持不变。
- 新符号保存在同一目录的 `EasyEDA-*.kicad_sym`。管理器会自动读取，如需在 KiCad 使用，请把新增符号库单独添加到 KiCad 的符号库表。
- 新封装和 STEP 分别写入原有的 `<库名>.pretty` 和 `3dmodels`。新封装会关联可用的同名模型。已有封装或符号的引用不会自动改写，请在 KiCad 中核对引用、位置和方向。

## 从源码运行

在项目根目录执行以下命令。若项目已有环境，可直接执行最后一行。

```sh
uv venv --python 3.12 .venv
uv pip install -r requirements.txt
.venv/bin/python main.py
```

离线测试使用临时库和模拟 API 数据，调用真实转换器。

```sh
.venv/bin/python -m unittest discover -v
```

macOS 打包使用仓库内的 PyInstaller 配置，生成 `dist/KiCad Library Manager.app`。

```sh
uv pip install "pyinstaller>=6.11,<7"
.venv/bin/python -m PyInstaller "KiCad Library Manager.spec"
```

Windows 在 Python 3.12 x64 下使用同一个 spec 构建，保留完整的 `dist/KiCad Library Manager` 目录。仓库的 **Build Windows** 工作流会运行测试并启动构建出的程序验证版本。

第三方依赖 easyeda2kicad 使用 [AGPL-3.0](https://github.com/uPesy/easyeda2kicad.py/blob/master/LICENSE)。
