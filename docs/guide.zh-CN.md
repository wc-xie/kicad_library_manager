# 从料号到 KiCad 元件库

[返回首页](../README.zh-CN.md) · [English](guide.md)

截图使用演示库。首次体验时，打开 **Settings**，在 **Library root path** 选择空文件夹，将 **KiCad library name** 填为 `Demo`，**KiCad path variable** 填为 `DEMO_ROOT`，点击 **OK**。接入已有库时，请使用原有库名和路径变量。

全新安装默认使用系统文档目录下的 `KiCad Library` 文件夹，库名为 `MyLibrary`，路径变量为 `KLM_ROOT`。已保存的配置优先。若之前一直使用旧版默认值且未保存过设置，请在导入前通过 **Settings** 选回原有目录、库名和路径变量。

## 1. 按立创编号导入单个元件

![EasyEDA 显示 C16581 的符号和封装预览](images/easyeda.png)

1. 打开 **EasyEDA**，在 **LCSC number** 中输入 `C16581`，点击 **Search**。
2. 对照数据手册核对型号和封装。左图是符号，右图是封装，中央的红色区域是 9 号焊盘。
3. 勾选 **Symbol** 和 **Footprint**。如果提供模型，可同时勾选 **3D model (STEP)**，然后点击 **Import**。

更新已有元件时，只需补资料就保持文件选项未勾选。若弹出替换提示，请先核对文件再确认。

## 2. 按型号查找缺失资源

![Library gaps 显示 AMS1117-3.3 缺少封装和 STEP](images/search.png)

打开 **Find CAD**，在 **Library gaps** 中选择一行，搜索框会自动填入型号。图中的 `AMS1117-3.3` 缺少封装和 STEP，可按来源选择操作。

- **Search JLCPCB** 在应用内显示结果。双击一行即可暂存 EasyEDA 资源。
- **SnapEDA** 和 **Ultra Librarian** 在浏览器中打开检索页，无需 API key。网站可能要求登录。下载 KiCad ZIP 或 STEP 后，将文件拖进窗口。
- **Add files** 支持 ZIP、`.kicad_sym`、`.kicad_mod`、`.step` 和 `.stp`。**Saved ZIPs** 可重查库内 `source/` 的归档。云端文件需先下载到本机。

点击 **Match missing parts online** 并确认后，应用会把当前范围内的立创编号或型号发送到 JLCPCB / EasyEDA。没有立创编号时，仅在型号唯一且精确匹配时自动暂存。

## 3. 核对候选并写入

![Import review 保留已有符号，右侧预览候选封装的四个焊盘](images/review.png)

图中已有符号，因此 **New files** 只列出封装和 STEP。先核对 **Target MPN**，再从右侧下拉框逐一查看候选资源。拖动 STEP 预览可旋转模型。

只有确认别名对应同一元件时才使用 **Set target**。即使引脚和焊盘数量相同，也要核对编号与位置。取消勾选存疑项，点击 **Add selected** 写入选中内容。

## 4. 按立创编号批量补全

![Batch Update 显示选中的稳压器可补充分类、封装和 STEP](images/batch.png)

对于已有立创编号的元件，可以直接用这条流程代替第 2、3 步。

1. 打开 **Batch Update** 检查全库，或多选记录后右键点击 **Batch Update Selected**。
2. 勾选要检查的字段和文件，点击 **Preview changes**。预览会联网查询，不写入库，缺少编号的记录会跳过。
3. 查看 **Additions** 和 **Status**。图中的稳压器还可以补充分类。取消勾选不需要的行，点击 **Add selected**。点击 **Stop** 会保留已完成的新增内容。

## 5. 在 KiCad 中使用

- 在“配置路径”中将 `DEMO_ROOT` 指向库根目录。生成 `Demo.pretty` 和 `Demo.kicad_sym` 后，分别加入封装库表和符号库表。
- **Find CAD** 和 **Batch Update** 新增的符号统一追加到 `Demo.kicad_sym`，保留原有符号定义，并在修改前备份到 `backups/`。KiCad 只需注册主符号库。
- 在 KiCad 中检查封装引用、STEP 路径、原点和方向。补入文件不会改写原有引用。

## 升级已有元件库

点击 **Merge symbols** 合并旧版增量符号库。操作会先备份主库及输入文件，遇到定义冲突时停止。合并后的输入文件保留为 `.kicad_sym.merged` 归档，重复执行不会再修改主库。合并后请在 KiCad 中重新加载符号库。

状态栏分别显示元件、符号、封装和模型数量。只有封装或模型的记录不会出现在 KiCad 的符号选择器中。
