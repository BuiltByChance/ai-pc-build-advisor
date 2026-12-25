# 主板供电与 BIOS
## 插槽与供电约束
CPU 插槽须匹配，但还需看主板供电能力及散热设计，尤其是长期高负载。项目用按平台/芯片组估计的负载上限筛选，这些数值为保守参考。具体主板应核对厂商支持名单、功耗设置及可靠的同条件测试。
资料依据：[项目兼容性检查](https://github.com/BuiltByChance/ai-pc-build-advisor/blob/9212a224d6f29ade173f0e55f7494d4d3149ba90/services/hardware_service.py)；[ASUS CPU 与内存支持列表](https://www.asus.com/support/faq/1043883/)

## BIOS 兼容性
同插槽不保证已有 BIOS 识别最新处理器。查主板完整型号与硬件版本，然后在厂商 CPU Support 页面查最低兼容 BIOS。Intel 600/700 系列跨代升级及 AMD 600 系列搭配新代 CPU 可能需要更新。
资料依据：[Intel 主板 BIOS 更新说明](https://www.intel.com/content/www/us/en/support/articles/000092294/processors/intel-core-processors.html)；[AMD AM5 芯片组](https://www.amd.com/en/products/processors/chipsets/am5.html)；[ASUS CPU 与内存支持列表](https://www.asus.com/support/faq/1043883/)

## 安全更新流程
按具体主板厂商的维护说明备份重要数据、使用准确型号对应的固件文件，保证电源稳定。若当前 CPU 无法启动，先核对主板是否具备厂商注明的无需 CPU 刷写功能或求助售后。
资料依据：[Intel 主板 BIOS 更新说明](https://www.intel.com/content/www/us/en/support/articles/000092294/processors/intel-core-processors.html)；[ASUS CPU 与内存支持列表](https://www.asus.com/support/faq/1043883/)
