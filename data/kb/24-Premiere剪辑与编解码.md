# Adobe Premiere 剪辑与硬件编解码
## H.264 与 HEVC 硬件加速
Premiere 对 H.264/AVC 和 HEVC 的硬件解码有素材格式、平台和驱动条件。H.265 10-bit 4:2:2 是否能硬解与具体硬件及软件版本相关，需要按 Adobe 支持表核对。单看显存容量无法判断编解码能力。
资料依据：[Adobe Premiere 硬件解码支持](https://helpx.adobe.com/premiere/desktop/get-started/technical-requirements/supported-codecs-and-drivers-for-hardware-accelerated-decoding.html)；[Adobe Premiere 硬件编码](https://helpx.adobe.com/premiere/desktop/get-started/technical-requirements/enable-hardware-encoding-support.html)

## 4K 多轨的容量
Adobe Premiere 系统需求对 HD 与 4K 级素材给出不同推荐内存。考虑多轨、效果、素材尺寸及同时运行的软件；SSD 用于系统、媒体和缓存，优先确认足够容量与持续吞吐。
资料依据：[Adobe Premiere 系统需求](https://helpx.adobe.com/premiere/desktop/get-started/technical-requirements/adobe-premiere-pro-technical-requirements.html)；[Adobe 专业音视频硬件指南](https://helpx.adobe.com/content/dam/help/attachments/hardware-recommendations.pdf)

## 播放与导出验证
时间线播放可受解码和特效影响，导出需检查编码器支持的格式、色度取样和位深。可使用同素材、同工程的实际测试比较播放掉帧与导出耗时；使用代理素材减轻编辑负荷。
资料依据：[Adobe Premiere 硬件解码支持](https://helpx.adobe.com/premiere/desktop/get-started/technical-requirements/supported-codecs-and-drivers-for-hardware-accelerated-decoding.html)；[Adobe Premiere 硬件编码](https://helpx.adobe.com/premiere/desktop/get-started/technical-requirements/enable-hardware-encoding-support.html)；[Adobe 专业音视频硬件指南](https://helpx.adobe.com/content/dam/help/attachments/hardware-recommendations.pdf)
