# 五阶段更新循环与门禁

## 循环阶段

每次更新按固定顺序执行：

```text
自我学习 → 更新 → 自检 → 解决问题 → 测试 → 闭环
```

1. **自我学习**：读取入口文档、事实基线与相关条目，明确本次变更依据；
2. **更新**：只改允许改的层，同步关联文件、台账与基线；
3. **自检**：运行结构、命名、元数据、敏感信息、交叉引用等检查；
4. **解决问题**：修复自检失败项；失败状态保留，修复后重跑自检；
5. **测试**：运行独立测试与基线校验，确认体系仍可用；
6. **闭环**：测试通过且自检通过才允许写入轮次台账并闭环。

## 脚本用法

```bash
python3 scripts/cycle.py --root <workspace> start --learn "本次学习到的依据"
python3 scripts/cycle.py --root <workspace> update --note "本次改了什么"
python3 scripts/cycle.py --root <workspace> check
python3 scripts/cycle.py --root <workspace> fix --note "修复了什么"
python3 scripts/cycle.py --root <workspace> test
python3 scripts/cycle.py --root <workspace> close --note "闭环说明"
python3 scripts/cycle.py --root <workspace> status
python3 scripts/cycle.py --root <workspace> list
```

没有进行中轮次时，也可独立体检：

```bash
python3 scripts/cycle.py --root <workspace> test --standalone
```

自检与基线校验：

```bash
python3 scripts/selfcheck.py --root <workspace> --log <workspace>/selfcheck.log
python3 scripts/verify_baseline.py --root <workspace>
```

## 门禁规则

- 自检未通过：`close` 拒绝闭环，返回退出码 2；
- 测试未通过：`close` 拒绝闭环，返回退出码 2；
- 没有进行中轮次：`close` 拒绝闭环；
- 修复后必须重跑 `check`，不能用修复动作直接覆盖失败状态。

## 自检项

- 五份元规范存在；
- 业务条目命名符合 `YYYYMMDD-NNN`；
- 元数据头齐全；
- 无明文凭据、签名参数、硬编码设备路径；
- 交叉引用编号存在；
- 元规范含版本锚点；
- 存在更新日志或变更记录；
- 基线指纹一致；
- 测试通过。

## 轮次台账

轮次台账保存每一轮的编号、阶段、自检结果、测试结果、闭环说明。台账只追加，不覆盖历史行。
