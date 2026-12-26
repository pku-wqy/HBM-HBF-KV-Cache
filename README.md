# 面向大模型推理的 HBM–HBF 分层存储 KV Cache 写入准入与替换机制

本项目研究 HBM 逐出历史 KV 块时，哪些块值得写入 HBF，以及 HBF 应优先保留哪些块。Hit/Hint21 在写入前检查直接父块，在队列占用达到 21 项时根据 Hit 和 Hint 筛选候选块。读回过的块优先进入保护区。

[仿真代码](code/simulate.py) · [控制器 RTL](code/hardware/rtl) · [实验结果](code/results)

## 汇报与实验对应关系

| PPT 页码 | 实验 | 运行命令（在 code 目录下） | 参考结果 |
|---|---|---|---|
| 7–8 | Always 原始到达率，比较 32 项与 512 项写缓冲 | `python run.py gaps` | [前缀缺口](code/results/prefix_gaps.csv) |
| 11、18 | Hit/Hint21 控制器，含 512 项元数据表 | `bash hardware/test.sh`、`bash hardware/area.sh` | [综合结果](code/results/controller_area.csv) |
| 13、15–17 | 五种策略各回放对话与 Agent 两条轨迹 | `python run.py main` | [十组结果](code/results/strategy_comparison.csv) |

第 13 页给出原始轨迹的平均到达率，分别为 3.61 和 7.02 请求/秒。第 15–17 页把每个到达时间间隔放大到原来的两倍，平均到达率降为 1.80 和 3.51 请求/秒。各组使用相同的对话 7,219 条和 Agent 14,165 条测试请求，最大并发为 8，均从空缓存启动。第 8 页采用 512 项复现无队满拒写的对照，待写峰值分别为 332 和 252 项。

## 仿真

建议使用 Linux 或 WSL2 和 Python 3.11。在仓库根目录执行以下命令。安装依赖后，回放使用随附的轨迹和模型参数，CPU 即可运行。

```bash
cd code
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py smoke
python run.py main
python run.py gaps
```

快速测试只回放前 100 条对话请求。完整实验自动将新结果与 `results/` 中的参考值逐项比较。默认输出到 `outputs/`，各组保留仿真配置、计数器和逐请求记录。可用 `python run.py main --verify-only` 复核已有输出。

单独运行一种策略时，使用 `python simulate.py conversation hit_hint21 outputs/single --rate 0.5`。轨迹可选 `conversation`、`toolagent`，到达率倍率可选 `0.5` 或 `1.0`。

| 策略 | 命令参数 | 写入规则 | HBF 替换 |
|---|---|---|---|
| Always | `always` | 尝试写入全部逐出块 | 单区 LRU |
| ELAR-Q | `elar_q` | 按特征查表，队列门槛 16 | 单区 LRU |
| Dual | `dual` | 检查直接父块 | 动态双区 |
| Dual-Q20 | `dual_q20` | 父块检查后查表，队列门槛 20 | 动态双区 |
| Hit/Hint21 | `hit_hint21` | 父块检查后根据 Hit、Hint 和待写数筛选 | 动态双区 |

五种策略均执行去重和容量检查。每个 KV 块包含 512 个 token，大小为 6 MiB。写入量按写入块数折算，输入复用率按复用 token 数除以总输入 token 数计算。P95 TTFT 从请求到达计时，包含排队时间，单位为秒。性能来自单卡 H100 计算模型和 HBF2 存储模型的离散事件仿真，读写共用一条串行服务通道。

## 控制器验证与综合

在 `code/` 下运行。已有 Icarus Verilog 时可以直接运行 `bash hardware/test.sh`。完整综合使用 Ubuntu 22.04 x86-64、Yosys、ABC 与 ASAP7 RVT TT。准备脚本需要 Python 3、dpkg-deb、libarchive 和网络连接，按清单下载并校验工具与单元库，解压到项目内的 `.eda/`。已有相同离线归档时，可在准备命令后添加 `--cache 归档目录`。

```bash
python hardware/tools/prepare.py .eda
bash hardware/test.sh
bash hardware/test.sh replay
bash hardware/area.sh
```

准备命令只需执行一次。`replay` 将两条轨迹中的准入决策逐事件与 RTL 比较。第 18 页对应 `parent_with_table` 和 `hit_hint_with_table` 两行。面积为布局前标准单元面积，包含触发器实现的元数据表，不含外部目录、DMA 和 HBM 数据缓冲。

## 代码与数据来源

- [simulate.py](code/simulate.py) 实现父块检查、Hit/Hint 筛选和动态双区管理。[simulator](code/simulator) 负责接入推理调度器、缓存查找和异步写队列。[diagnose.py](code/diagnose.py) 统计首个缺块后仍有可读块的请求。
- [inputs](code/inputs) 包含 [Mooncake FAST’25](https://github.com/kvcache-ai/Mooncake/tree/3cca71daccf2a7afb8fe3f0295358f70e3a69fdb/FAST25-release) 轨迹、来源清单、许可文件、训练与测试划分、查找表。运行 `python simulator/train_lut.py` 可从训练段重建并核对 ELAR 查找表。
- [third_party/tokensim](code/third_party/tokensim) 保留 [TokenSim-HBF](https://github.com/pku-lemonade/TokenSim/tree/0b8d75184f404ab95b69dc0e003ad5623946db0d) 的仿真源码子集和版本标识。本项目采用 TransformerRoofline 后端。上游模型说明见 [HBF Sucks? v4](https://arxiv.org/abs/2608.11668v4)。
