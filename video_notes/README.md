# 价格行为学视频图文笔记

本目录收录 B 站「价格行为学」系列（UP 主：沈见微的K线手记，合集 season 9543936，共 33 集）的截图图文笔记，以及从视频规则复现到策略验证的全部代码与文档。

## 目录

- `notes/`：33 份 DOCX 图文笔记，每份含 14 张 720p 原片截图 + 逐张中文解读。
- `metadata/`：视频元数据与全部验证结果 JSON（规则复现、对齐、闸门实验）。
- 根目录脚本：`
  - `download_collection.py`：下载合集全部 33 集视频（直连 B 站 API，无需 yt-dlp/ffmpeg），存到 `bili_downloads/collection/`。
  - `extract_hd_frames.py`：用 ffmpeg 从原片按时间戳抽取高清帧（1280×720），存到 `notes/E*/screenshots_hd/`。
  - `assemble_notes_hd.py`：用高清帧重建 33 份 DOCX。
  - `prepare_notes.py`：下载故事板并裁剪 14 帧/集（无 ffmpeg 时的降级方案）。
  - `assemble_notes.py`：用故事板帧生成 DOCX。
  - `_build_docx.py`：最初单集（双顶和双底）DOCX 生成脚本。

## 视频

视频文件（735MB）不在仓库内，可运行 `download_collection.py` 重新下载。
截图由 `extract_hd_frames.py` 从原片抽取，因此不依赖视频文件即可阅读 DOCX。

## 规则复现与验证

代码与报告位于 `../research/pa_pattern_validation/`（规则台账、检测器、对齐、闸门实验）。
视频规则已加入 `../prompt_engineering/文件28-双重顶底与微型结构.txt` 与 `../docs/rule_registry.md`。
闸门实验结论：候选规则（R-DT-01 不适用 + R-WG-01 满足）使 v064 回测总 R 从 255.86 升至 261.36（+5.50R），但 bootstrap 不显著（P=0.152），默认关闭。

## 来源

- 视频：https://b23.tv/Gjx7g1a
- 内容为交易知识教学，不构成投资建议。系列参考 Al Brooks 价格行为学著作，内容为个人学习整理。
