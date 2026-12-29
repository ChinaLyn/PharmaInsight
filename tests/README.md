# 自动化测试

在[项目根目录](../README.md)执行以下命令。测试使用 Python 标准库 unittest、固定快照和模拟响应，无需外部模型或 API 密钥。测试依赖同级的 evals 包及 data/research 数据。

```bash
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p 'test_roles.py' -v
```

第一条运行完整套件，第二条仅运行协作测试。成功时输出 OK。可将文件名替换为下表任一模块进行定位。

| 测试模块 | 主要验证对象 |
|---|---|
| [test_research.py](test_research.py) | 研究范围、统计、记忆、引用与模型调用边界 |
| [test_public.py](test_public.py) | 公开数据接入、选源及异常 |
| [test_regions.py](test_regions.py) | 中国参与、跨地区和地点缺失的分类与合计 |
| [test_strategy.py](test_strategy.py) | 条件解析、技能规划、摘要片段及商业边界 |
| [test_business.py](test_business.py) | 申报编号、金额冲突、季度混入和分母为零 |
| [test_roles.py](test_roles.py) | 权限、版本冻结、并发审批、退回和重开 |

如果统计结果变化，先检查[数据快照及口径](../data/README.md)，再核对筛选规则和预期集合。涉及题库通过率、在线模型格式和失败案例的验证见[评测说明](../evals/README.md)。

### 可复现的范围检查

| 问题 | 交付快照中的预期行为 |
|---|---|
| KRAS 排除 III 期 | 97 项。只看 III 期时为 11 项 |
| KRAS 2024 年正在招募 | 仅列出采集日为 RECRUITING 的 10 项，年份按首次公开计算 |
| KRAS 2021 年和 2025 年对比 | 仅两年，14 和 23 项。输入「2021 至 2025 年」才包含中间年份 |
| KRAS 中后期试验 | 先要求明确分期。含 II 或 III 期时保留混合分期，严格 III 期排除混合分期 |
| KRAS 授权交易金额 | 再鼎与 Mirati 一笔历史交易。首付 65、或有里程碑最高 273，单位为百万美元 |
