# 清鉴业务工作台设计系统 v1.0.0

从用户指定的清鉴离线演示 v1.2 提炼的前端设计系统，包含可直接打开的示例、独立样式、原生 JavaScript 组件和六类场景模板。原始清鉴文件保持不变。本模板不修改或接管任何现有业务系统。

## 直接查看

双击 [离线单文件](E:/屹通/templates/qingjian-workbench/dist/清鉴风格-通用工作台-v1.0.0.html) 即可使用，无需安装 Node、联网或启动服务。也可以直接打开 [源码版入口](E:/屹通/templates/qingjian-workbench/index.html)。

预览中可切换清收／合同审查、电脑／平板／手机、标准／紧凑密度、AI 状态。六类模板为工作台、台账、详情、材料核验、文档编写与审阅、采集与确认；“设计规范”展示颜色、字体和组件状态。

所有示例数据、来源摘录、AI 结果、识别和办理回执均为 **TEST_ONLY**。保存草稿实际使用浏览器本机存储，并按项目 id 隔离；存储不可用时明确退为当前会话。没有银行、业务后端、OCR、模型、消息或跨设备同步接入。

## 用到现有系统中

如果只采用风格，按顺序引入 `assets/fonts.css`（可选）、`assets/tokens.css`、`assets/qingjian.css`，把要优化的区域包在 `.qj` 内。样式类和变量均使用 `qj` 前缀，不依赖本示例的业务 JavaScript。

```html
<div class="qj">
  <section class="qj-card">
    <div class="qj-card__head"><h2>需要关注</h2></div>
    <button class="qj-button qj-button--primary" type="button">进入办理</button>
  </section>
</div>
```

Vue／React 等系统可以直接使用同一套 CSS 类和 Token，保留原有路由、表单和状态管理。完整页面则通过 `Qingjian.mount(element, {config, data, adapter, avatar})` 使用；修改业务字段与接入方式见 [适配说明](E:/屹通/templates/qingjian-workbench/INTEGRATION.md)。

## 生成自己的演示实例

修改 `examples/project-config.json` 中的名称、项目 id、导航名称和办理阶段，然后运行：

```powershell
python -B E:/屹通/templates/qingjian-workbench/tools/create_instance.py --config E:/屹通/templates/qingjian-workbench/examples/project-config.json --out D:/CodexRuntime/my-qingjian-demo
```

输出目录必须是新目录；生成器拒绝覆盖已有目录，也拒绝通过 junction、符号链接或其他 reparse point 写入。双击输出的 `index.html` 使用。生成结果仍为合成演示，按项目 id 使用独立的本机草稿键。

## 文件职责

| 文件 | 用途 |
| --- | --- |
| `assets/tokens.json` | 原始值、语义、组件三层设计 Token 的真源 |
| `assets/tokens.css` | 构建生成的 CSS 变量 |
| `assets/qingjian.css` | 有作用域的组件、布局、适配与交互状态样式 |
| `assets/qingjian.js` | DOM 组件、六类模板、适配器接口、原生对话框与来源抽屉 |
| `examples/fixtures.js` | 两套合成业务数据及本机演示适配器 |
| `examples/gallery.js` | 预览切换和示例路由 |
| `DESIGN.md` | 设计风格、组件、状态及迁移规则 |
| `INTEGRATION.md` | 数据结构、适配器返回值及接入边界 |
| `source-provenance.json` | 原页及复用字体／头像的来源与哈希 |
| `VERIFICATION.md` | 本次实际验证结果、失败修复及未验证范围 |

字体沿用原页内嵌的 Noto Sans SC、Noto Serif SC、Barlow 子集，别名为 QJ Sans、QJ Serif、QJ Numbers。子集外字符回退到本机中文字体；没有下载或宣称提供完整中文字库。小鉴 SVG 也来自同一原页。

## 修改与重新构建

修改 `assets/tokens.json` 后运行以下命令，更新 CSS 变量、离线单文件和便携源码 ZIP：

```powershell
python -B E:/屹通/templates/qingjian-workbench/tools/build.py --package
```

构建只使用 Python 标准库，不安装依赖或下载资源。源码 ZIP 包含模板与使用文档；浏览器截图、内部日志和临时测试实例保存在 D 盘验证目录，不混入源码包。

当前规范源位于 `E:/屹通/templates/qingjian-workbench/`。Z 盘不可用时本地保留成果、来源 manifest 与验证证据，不表示已完成 Z 盘归档。
