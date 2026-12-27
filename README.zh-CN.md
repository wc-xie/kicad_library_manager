# KiCad Library Manager

[English](README.md) · **简体中文**　|　[下载应用](https://github.com/wc-xie/kicad_library_manager/releases/latest) · [图文教程](docs/guide.zh-CN.md)

在一个桌面应用中管理 KiCad 符号、封装和 STEP 模型。查看元件缺少哪些文件，核对候选资源，再按需导入。

![演示库中选中的稳压器缺少封装和 3D 模型](docs/images/library.png)

选中的 **AMS1117-3.3** 已有符号。右侧两个叉号表示缺少封装和 3D 模型。

## 选择功能

| 手头的资料 | 功能入口 | 用途 |
| --- | --- | --- |
| 立创编号 | **EasyEDA** | 预览元件，通过 [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) 转换并导入所选资源。 |
| 厂商型号（MPN） | **Find CAD** | 在应用内检索 JLCPCB，或打开 SnapEDA、Ultra Librarian 网页，下载后核对并导入。 |
| 待补全的元件库 | **Batch Update** | 按立创编号预览可补充的字段、分类和 CAD 文件。 |
| 待整理的元件 | **Library** | 按分类筛选，用分组和项目管理元件。 |

新符号统一进入主库并自动备份，**Merge symbols** 可合并旧增量库。**Find CAD** 和 **Batch Update** 保留已有定义，只补缺失资源。单件 **EasyEDA** 操作可以在确认后更新已有资料或文件。

## 快速开始

1. 下载适用于 **macOS Apple Silicon** 或 **Windows x64** 的[最新发行版](https://github.com/wc-xie/kicad_library_manager/releases/latest)并解压。macOS 用户将应用移入“应用程序”，Windows 用户保留完整目录并运行 `KiCad Library Manager.exe`。
2. 打开 **Settings**，选择库目录。初次体验可使用空文件夹。
3. 按[图文教程](docs/guide.zh-CN.md)导入元件，并在 KiCad 中关联元件库。

[从源码运行、测试与构建](docs/development.md)
