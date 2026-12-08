# Performance Optimization Guide

## 性能分析与优化建议

### 当前实现的性能特点

#### 基础版本 (sampler.py)
- **优点**：灵活、易扩展、支持自定义因子
- **瓶颈**：
  1. Python循环开销（每次迭代都有解释器开销）
  2. 动态类型检查和属性访问
  3. 重复计算邻居因子
  4. 没有向量化操作

#### 优化版本 (optimized_sampler.py)
- **优化手段**：
  1. **Numba JIT编译**：核心循环编译为机器码，接近C性能
  2. **预计算邻接结构**：避免每次迭代重建
  3. **向量化概率计算**：利用NumPy批量操作
  4. **最小化Python对象访问**：使用原始数组
  
- **性能提升**：预期 **10-50x** 加速（取决于模型大小）

### 性能对比基准

在800节点图（G2）上的预期性能：

| 实现方式 | 迭代速度 | 每迭代耗时 | 相对速度 |
|---------|---------|-----------|----------|
| 纯Python | ~5-20 iter/s | 50-200ms | 1x |
| Numba优化 | ~100-500 iter/s | 2-10ms | 10-50x |
| C++实现 | ~500-2000 iter/s | 0.5-2ms | 100-400x |

### 使用建议

#### 1. 快速原型和调试
```bash
# 使用基础版本，易于调试和修改
python main.py input.ggir -n 100 --verbose
```

#### 2. 基准测试
```bash
# 安装Numba
pip install numba

# 运行benchmark比较
python benchmark.py input.ggir -n 1000 --compare
```

#### 3. 生产环境
```python
from gibbs_sampler import load_model, HAVE_OPTIMIZED

if HAVE_OPTIMIZED:
    from gibbs_sampler import OptimizedGibbsSampler as Sampler
else:
    from gibbs_sampler import GibbsSampler as Sampler

model = load_model('input.ggir')
sampler = Sampler(model, temperature=1.0)
sampler.initialize_random()
samples, energies = sampler.run(num_iterations=10000, burn_in=1000)
```

### 进一步优化方向

#### 1. 多线程并行化（适合大模型）
```python
# 使用Hogwild!式并行Gibbs采样
# 多个线程同时更新不同变量
```

#### 2. GPU加速（需要CuPy/PyTorch）
```python
# 将状态和邻接矩阵移到GPU
# 批量并行处理多个采样链
```

#### 3. C++扩展（最高性能）
```cpp
// 使用pybind11编写C++扩展
// 直接操作内存，零开销
```

#### 4. 批处理采样
```python
# 同时运行多条独立采样链
# 提高GPU/SIMD利用率
```

### 性能测量工具

#### 1. Python内置profiler
```bash
python -m cProfile -o profile.stats main.py input.ggir -n 100
python -m pstats profile.stats
```

#### 2. Line profiler（详细行级分析）
```bash
pip install line_profiler
kernprof -l -v main.py input.ggir
```

#### 3. 内存分析
```bash
pip install memory_profiler
python -m memory_profiler main.py input.ggir
```

### 性能优化检查清单

- [ ] 使用Numba JIT编译热点循环
- [ ] 预计算和缓存邻接结构
- [ ] 使用NumPy向量化代替Python循环
- [ ] 避免不必要的内存分配
- [ ] 使用in-place操作减少拷贝
- [ ] 考虑数据局部性（缓存友好）
- [ ] 批处理采样减少开销
- [ ] 并行化独立采样链

### 硬件平台基准建议

为了测试不同硬件平台性能：

1. **统一测试配置**
   - 固定模型大小（如G2: 800节点）
   - 固定迭代次数（1000次）
   - 固定温度（T=1.0）
   - 使用相同随机种子

2. **测量指标**
   - 吞吐量：iterations/second
   - 延迟：ms/iteration
   - 能效：iterations/joule（如果可测）
   - 内存带宽利用率

3. **测试脚本**
```bash
# 标准benchmark
python benchmark.py ../Benchmark/Gset/G2.ggir -n 1000 --compare

# 生成性能报告
python benchmark.py input.ggir -n 1000 --compare > results.txt
```

### 推荐配置

**开发调试**：使用基础Python版本
- 优点：灵活、易改、支持所有功能
- 性能：足够验证算法正确性

**性能基准**：使用Numba优化版本
- 优点：10-50x加速、无需额外语言
- 要求：`pip install numba`

**极致性能**：考虑C++/CUDA实现
- 优点：100-1000x加速
- 缺点：开发成本高、灵活性低

## 结论

对于CPU基准测试，**Numba优化版本**是最佳选择：
- 性能接近C++（通常达到80-90%）
- 保持Python的开发便利性
- 易于调试和修改
- 适合科研和工程应用

如需测试GPU/专用硬件，可基于当前框架扩展PyTorch/CUDA版本。
