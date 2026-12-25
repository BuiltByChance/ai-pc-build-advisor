# Blender Cycles 渲染、GPU 后端与显存
## CUDA OptiX HIP oneAPI
Cycles 支持不同 GPU 渲染后端，例如 NVIDIA CUDA/OptiX、AMD HIP、Intel oneAPI，具体显卡和驱动支持需查对应 Blender 版本文档。设置首选项中的渲染设备，并在具体场景选择 GPU Compute。
资料依据：[Blender Cycles GPU 渲染文档](https://docs.blender.org/manual/en/4.4/render/cycles/gpu_rendering.html)

## 场景数据与显存
渲染场景的几何体、纹理、加速结构及缓存会占用显存。复杂场景超出容量可能触发系统内存回退或失败，具体取决于后端和版本。实际项目需根据场景规模选择 GPU 与内存。
资料依据：[Blender Cycles GPU 渲染文档](https://docs.blender.org/manual/en/4.4/render/cycles/gpu_rendering.html)

## Blender Open Data 分数
Blender Open Data 用 Cycles 渲染测试评估设备单位时间的渲染样本处理能力。比较时筛选相同 Blender 版本、设备和后端等条件。社区样本中位数可做参考，与游戏帧率、CAD 视图或视频转码是不同测试任务。
资料依据：[Blender Open Data 测试说明](https://opendata.blender.org/about/)
