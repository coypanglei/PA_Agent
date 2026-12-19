# 结构计算等价提速核查

[完整原始验证记录](<../../STRUCTURAL_FAST.md>)保留作者实测、逐项等价范围、源码哈希和集成限制。

新增[structural_fast.py](<../../pa_engine/price_action/structural_fast.py>)只优化历史pivot查找和逐行访问，不改变PA规则、参数、事件ID、确认时间及快照。原[structural.py](<../../pa_engine/price_action/structural.py>)保持不变，是对照oracle。

主代理已独立运行[test_structural_fast.py](<test_structural_fast.py>)，7项通过，耗时16.001秒。包含3个种子各10000棒、实际默认/快/慢配置、全部原片合成约束样本、原selftest双实现、前缀/后缀扰动、多空镜像、等高与配置边界。比较使用check_exact=True，额外递归比较对象类型、值及字典次序。

作者对5000与20000棒三配置的实际输出也完整比较，单次本机加速约8.23–11.62倍。这不是全数据普遍等价证明，也不是421701棒耗时预测。首次真实全历史使用必须核对旧baseline逐笔一致，收益比较不得将计算变快当规则改善。

研究harness只在context准备阶段局部替换其依赖并finally恢复，不全局替换原结构函数，不改变生产默认。运行前后记录所有源哈希，连同有限范围等价证据保存。若source或环境变更要重新验证。

原实现哈希1f0fec6fadc1b1cecee594b7f0d716b90ce93bcc550e97cdb42594418d0a283f，快实现哈希0b44cb411dcb2091ee08694b58c599f96b13765a35cd49a571d67cba3ec05266。
