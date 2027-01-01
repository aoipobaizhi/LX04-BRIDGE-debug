# LX04-Plug

独立的 Windows 插座读数程序，按 GPL-3.0-or-later 发布，许可文本在本目录的 LICENSE。第三方客户端为 [mijiaAPI](https://github.com/Do1e/mijia-api)，其他依赖声明见源码包 licenses 目录。此程序由 LX04 通过命令行启动，主程序只读取 reading.json。请勿将个人账户数据放入构建目录。

## 从源码构建

先在项目根目录构建电脑端。然后用带 Tk 的 Windows Python 3.12 x64 创建单独的虚拟环境，在该环境中从项目根目录运行下列命令。

```powershell
python -m pip install -r host/plug/requirements.txt pyinstaller==6.22.3
python host/plug/check_meter.py
python host/plug/build_helper.py
```

输出目录为 dist/LX04-PC-Bridge-Host/LX04-Plug。主程序的「设置 → 米家插座」负责调用 --setup 或 --background，并用 --parent 传入父进程 ID。只读接口限定为设备列表、功率、统计。授权数据只应由当前 Windows 用户通过系统 DPAPI 存取。请使用米家扫码，勿向任何人提供登录二维码、授权文件或密码。

## 型号和单位

标准版 xiaomi.plug.04 使用 11.2（W），通过米家云端直接请求设备读数，每轮结束约 6 秒后更新。每日用电查询 11.1 的 stat_day_v3，结果按本地日期匹配。若功率超过 30 秒、今日无有效数据或同日记录冲突，显示 —。离线检查不会向真实设备发送数据。
