# v0.7.0 随包地图与家族数据

默认数据位于 `aiwar/data/west_north/`，二维底图位于 `godot/assets/`。目录名沿用历史布局，**本海军分支默认运行九国（原八国加诺德），不再仅运行西/北帝国**。首次运行不需要原游戏、游戏 DLL、原始场景或另行下载地图包。

## 当前运行范围

| 默认 ID | 王国 ID | 国家 | 城镇 | 城堡 | 村庄 | 家族 | 初始领主队 |
|---:|---|---|---:|---:|---:|---:|---:|
| 0 | `empire_w` | 西帝国 | 6 | 8 | 31 | 9 | 18 |
| 1 | `empire` | 北帝国 | 6 | 9 | 32 | 9 | 17 |
| 2 | `empire_s` | 南帝国 | 7 | 8 | 34 | 9 | 18 |
| 3 | `khuzait` | 库赛特 | 6 | 9 | 35 | 9 | 18 |
| 4 | `battania` | 巴丹尼亚 | 5 | 8 | 33 | 8 | 20 |
| 5 | `vlandia` | 瓦兰迪亚 | 8 | 8 | 36 | 11 | 19 |
| 6 | `sturgia` | 斯特吉亚 | 7 | 8 | 32 | 9 | 18 |
| 7 | `aserai` | 阿塞莱 | 8 | 9 | 40 | 9 | 18 |
| 8 | `nord` | 诺德 | 4 | 9 | 34 | 9 | 18 |
| **合计** | | | **57** | **76** | **307** | **82** | **164** |

代码和报告中的 `cities` 包括城镇与城堡，合计 **133 个据点**。三个帝国共享帝国文化；诺德使用源数据中的文化 ID `nord`。本基线为原有六种文化保留已核实的特性修正，不为诺德编造额外特性。

本海军分支可将诺德选为参赛国，因为家族名、初始驻地与等级已按 War Sails 1.3.6 `NavalDLC/ModuleData/clans.xml` 补入（2026-10-31 本地 kingdom-census，文件 SHA256 `688ecc6046d0cdf3e092ae9669857ddbe26f2ac5695ea03251099c54172feb34`）。领主队名额仍按既有公式从等级计算，不是 atlas 构建脚本里曾硬编码的每族 3 队。更早的冻结发行版没有这份家族数据，因此那些版本不能把诺德选为参赛国。可在新局配置 `nations` 为 2–9 个不同的上述王国 ID。只初始化所选国家的据点、村庄、家族和部队；国家整数 ID 按所选顺序重新编号，王国字符串 ID 与稳定的地理区域索引不变。导航仍保留全图陆路，周边无人陆地可用于绕行。新局默认从同一导航网格重建可航行海网并派生港口，见 [RULES.md](RULES.md) 航海一节。关闭 `navy_enabled` 后仍无海运。运行时地图 ID 为本分支的 `calradia_nine_v1`；`navigation.json` 与 `settlements.json` 哈希未改。

## 数据文件

- `navigation.json`：原始游戏 XY 平面的导航顶点、面、地形类别、可通行标记与共享边连通。运行时坐标乘 1000；桥面与水面区别保留，忽略高低起伏及可通行地面的速度差。水面面在文件中标记为不可行走且没有邻接表；航海模块在运行时按共享边重建海网，不修改该文件，因此地图哈希不变。
- `settlements.json`：图标/城门坐标、城镇/城堡类别、村庄绑定、初始国家与家族所有权。实体移动使用城门坐标，图标位置可不同。
- `clans.json`：82 个家族的原始 ID、名称、王国、初始驻地及领地映射。原 73 族名称与驻地来自 1.5.6 SandBox `spclans.xml`；9 个诺德家族来自 War Sails 1.3.6 `NavalDLC/ModuleData/clans.xml`。其中 `clan_nord_1`、`clan_nord_3`、`clan_nord_9` 的 XML `initial_home_settlement` 并不是该族开局领有的据点，记录保持源值，不改写成领有地。
- `clan_tiers.json`：82 个家族等级、等级数据来源、XML 哈希（含诺德 `nord_source_xml_sha256`）、队伍上限公式版本说明与初始统治家族核实方法。
- `MAP_MANIFEST.json`：本版九国运行计数与上述四个 JSON 文件的 SHA-256。`navigation.json` 与 `settlements.json` 哈希保持原值。
- `godot/assets/` 中 PNG：根据派生二维几何绘制，没有使用原游戏材质或截图。

## 等级、队伍名额与统治家族的来源

这里区分三类证据，不能合并写成“完整 1.5.6 DLL 已复验”：

1. **家族等级、名称与初始驻地：**原版 1.5.6 SandBox `spclans.xml` 核实既有 73 族；诺德 9 族来自同批安装中的 War Sails 1.3.6 `NavalDLC/ModuleData/clans.xml`（2026-10-31 census）。
2. **NPC 基础领主队名额公式：**1.5.5 提取的 `DefaultClanTierModel`，并与公开 1.5.3 源码交叉核对。tier <3 为 1 队，tier 3–4 为 2 队，tier ≥5 为 3 队。这是总队数，不另加家主队；不模拟 `TalentMagnet` 加成。
3. **初始统治家族：**1.5.6 `spkingdoms.xml` 的王国 owner 英雄与 `spclans.xml` 的家族 owner 英雄匹配；诺德则用 War Sails 1.3.6 `kingdoms.xml` 的 `Hero.lord_7_1` 与 `clans.xml` 中 `clan_nord_1` 的 owner 匹配。九个匹配结果恰好都以 `_1` 结尾；后缀只是当前场景结果，不是一般选王法则。本版没有动态选举或王位继承模型。

地图及归属是真实来源的派生数据，初始化兵力、粮食、人口和各项行为仍是模拟器设定，不代表原版初始兵力或完整游戏机制。

## 哈希与替换

运行时 `aiwar.real_map.map_hashes()` 对四个 JSON 文件逐一计算 SHA-256，并写入新局配置的 `map_data_hashes`。加载记录时会核对地图数据身份；替换导航数据后应重启进程，不能混用已缓存的旧网格。

```sh
python -c "import json; from aiwar.real_map import map_hashes; print(json.dumps(map_hashes(), indent=2))"
```

`AIWAR_MAP_DIR` 可显式指定另一套兼容地图包；普通运行无需设置。更换任何数据都会改变实验身份，必须另存配置和结果，不覆盖历史数据。`tools/make_test_map.py` 仍提供原创矩形测试图，但只有明确生成并指定后才会使用，不会静默替换默认真实地图。

## 来源与许可

源数据版本声明为 Bannerlord 1.5.6 / War Sails 1.3.6。只随包提供派生坐标、通行拓扑、定居点/家族映射与几何底图，不分发原游戏二进制、完整场景、美术、私人存档或机器配置。

派生地图及底图不属于本项目原创代码的 MIT 授权范围；原游戏名称、世界设定和源地图的权利属于其权利人。项目不是官方产品，也不声称获得官方背书或许可。完整边界见 [DATA_NOTICE.md](aiwar/data/west_north/DATA_NOTICE.md)。
