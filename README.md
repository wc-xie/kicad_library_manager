# KiCad Library Manager

使用 Python 3.12 和 PySide6 开发。通过 [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) 1.0.1 转换符号和封装，下载 STEP 模型。联网检索只提交输入的 LCSC 编号给 EasyEDA 和 JLCPCB，下载 3D 时另向 EasyEDA 请求对应模型。预览直接使用本次查询的 CAD 数据。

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
uv pip install pyinstaller==6.22.3
.venv/bin/python -m PyInstaller "KiCad Library Manager.spec"
```

第三方依赖 easyeda2kicad 使用 [AGPL-3.0](https://github.com/uPesy/easyeda2kicad.py/blob/master/LICENSE)。
