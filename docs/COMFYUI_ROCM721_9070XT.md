# 使用说明_9070XT二次元生图

> AMD RX 9070 XT（gfx1201）+ ComfyUI 二次元生图速查手册
> 路径根目录：`E:\ComfyUI`

---

## 1. 环境概要

| 项目 | 配置 |
|---|---|
| ComfyUI 根目录 | `E:\ComfyUI` |
| 平台 | 原生 Windows ROCm（非 WSL） |
| ROCm 版本 | **7.2.1**，目标架构 **gfx1201** |
| PyTorch | **2.9.1+rocm7.2.1** |
| 界面语言 | 简体中文（`Comfy.Locale=zh` + `ComfyUI-DD-Translation` 汉化包） |
| 内容过滤 | **无任何审查 / NSFW 拦截器**，标签写什么就出什么 |
| 输出目录 | `E:\ComfyUI\output\` |

要点：本机为纯 ROCm 环境，不要混装 CUDA 版 torch；汉化只影响 UI 文案，不影响提示词解析，**提示词仍必须写英文标签**。

---

## 2. 三套预置工作流

存放路径：`E:\ComfyUI\user\default\workflows\`
在 ComfyUI 侧边栏「工作流 → 浏览」中直接双击加载。

| 文件 | 定位 | 步数 | CFG | 采样器 | 适用场景 |
|---|---|---|---|---|---|
| `01_Anima_Turbo_v1.2b_极速10步二次元.json` | Anima Turbo v1.2b | **10** | **1.0** | `euler` | 日常极速抽卡、批量海选、构图试错 |
| `02_Anima_Aesthetic_v1.1_精品二次元插画.json` | Anima Aesthetic v1.1 | **30** | **4.5** | `er_sde` | 成品级插画、立绘、封面图 |
| `03_WAI_Illustrious_v17_SDXL生态主力.json` | WAI-Illustrious v1.7（SDXL 生态） | **28** | **6.0** | `euler_ancestral` | 需要海量 SDXL / Illustrious 角色 LoRA、ControlNet、精细修图 |

选用建议：

- **先抽卡后精修**：用 `01` 跑 8～16 张挑构图 → 换 `02` 或 `03` 放大精修。
- **要挂角色 LoRA / ControlNet** → 只能走 `03`（SDXL 生态）。
- `02` 官方建议 **不要加 `score_*` 标签**（详见第 3 节），加了反而拉低画质。
- CFG 1.0 的 Turbo 工作流不要凭手感调高，超过 1.5 会明显发灰发硬。

---

## 3. Anima 提示词规则

Anima 系列（`01` / `02`）的标签语法与 Illustrious/SDXL 不同，务必区分。

### 3.1 基本规则

1. **标签全小写 + 空格分隔**，不要用逗号堆叠。
   ```
   1girl solo long hair blue eyes school uniform sitting on bed
   ```
2. **只有 `score_*` 系列保留下划线**，其余一律空格。
   ```
   score_9 score_8_up score_7_up   ← 仅 Turbo / 通用 Anima 用
   ```
3. **支持自然语言混写**：标签打底，句子补充氛围、镜头、光线。
   ```
   1girl solo, close-up portrait, soft rim light from the left,
   she is looking back over her shoulder with a faint smile
   ```
4. **画师风格加 `@` 前缀**：
   ```
   @big chungus @wlop @kagurachiki
   ```
   多个画师可并列，权重叠加。
5. **分级标签自选，工作流未硬编码锁死**：
   `safe` / `sensitive` / `nsfw` / `explicit`
   想要什么尺度就自己写进正向提示词，删掉即回到默认尺度。本机无拦截器，不需要额外解锁。

### 3.2 两套模型的差异

| | `01` Turbo v1.2b / `02` Aesthetic v1.1 | `03` WAI-Illustrious v1.7 |
|---|---|---|
| 标签风格 | 小写 + 空格，`score_*` 带下划线 | 传统 Danbooru 逗号标签 |
| `score_*` | Turbo 可用；**Aesthetic 建议不加** | 不用 |
| 画师前缀 | `@artist` | 直接写画师名 |
| 分级标签 | `safe/sensitive/nsfw/explicit` 自选 | 常规 nsfw 词即可 |

### 3.3 负向提示词

- `01` Turbo：CFG 1.0，负向影响很小，留空或只写 `blurry, lowres, bad hands` 即可。
- `02` / `03`：常规写法 `lowres, bad anatomy, bad hands, extra fingers, watermark, signature, text`。

---

## 4. 显存互斥与启动方式

9070 XT 单卡 16G，ComfyUI 与 Qwen4 不能同时占满显存，启动脚本已做互斥处理。

### 4.1 启动方式（二选一）

- 双击桌面快捷方式 **`启动ComfyUI_二次元生图.lnk`**
- 或运行 **`E:\ComfyUI\启动ComfyUI_9070XT.bat`**

脚本执行顺序：

1. **通知 Qwen4 卸载显存**
   ```
   POST http://127.0.0.1:18338/api/unload
   ```
2. 带以下参数启动 ComfyUI：
   ```
   --use-pytorch-cross-attention --bf16-unet --bf16-vae
   ```

参数含义：PyTorch 原生交叉注意力（绕过 xformers）、UNet 与 VAE 走 bf16，降低显存占用并规避 gfx1201 的算子兼容问题。**不要手动删掉这三个参数。**

### 4.2 首次启动慢是正常的

首次运行开启 `PYTORCH_TUNABLEOP_ENABLED=1`，会对 GEMM 算子做调优并把结果写入：

```
E:\ComfyUI\tunableop_9070xt.csv
```

- 首次启动多花几十秒到几分钟属正常，之后直接读缓存秒开。
- 若换了模型尺寸或分辨率区间导致重新调优，会再写一次。
- 怀疑 csv 损坏时删掉该文件即可重新生成。

### 4.3 Qwen4 中文提示词扩写助手

- `Qwen4 v1.4 中文提示词扩写助手` 依赖 **18338 端口在线**。
- 建议顺序：**先扩写 → 再出图**。扩写完成后让 Qwen4 卸载，再由启动脚本 / 手动释放显存给 ComfyUI，避免两者抢显存导致 OOM。
- 手动释放显存：
  ```
  curl -X POST http://127.0.0.1:18338/api/unload
  ```
- 18338 无响应时扩写节点会超时，先确认 Qwen4 服务已起。

---

## 5. 输出目录

所有出图默认写入：

```
E:\ComfyUI\output\
```

按工作流/时间自动命名，可直接在 ComfyUI 的「图片」面板中回看并拖回画布做图生图。

---

## 6. 常见问题速查

| 现象 | 处理 |
|---|---|
| 启动很慢、卡在加载 | 首次 TunableOp 调优，等 `tunableop_9070xt.csv` 生成完毕 |
| 报显存不足 / OOM | 确认 Qwen4 已 unload；关闭浏览器多余标签；降 batch size |
| 出图发灰、对比度差 | `01` 的 CFG 被调高了，回到 1.0 |
| `02` 画质反而变差 | 删掉提示词里的 `score_*` 标签 |
| 画师风格没生效 | 检查是否漏了 `@` 前缀 |
| 扩写节点超时 | Qwen4 的 18338 未在线 |
| 界面英文 | 确认 `Comfy.Locale=zh` 且 `ComfyUI-DD-Translation` 已启用 |
