import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "常见问题",
  description: "遂新脱敏常见问题：原帮助中心入口、安装与激活、识别效果、策略选择、导出与还原、隐私安全、购买与授权。",
};

export default function FaqPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">常见问题</span>
        <h1>常见问题解答</h1>
        <p>按主题整理了使用中最常被问到的问题。找不到答案时，可通过页面底部的支持邮箱或意见反馈联系。</p>
      </header>

      <section className="docs-section" id="install">
        <h2>安装与激活</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>macOS 提示「无法打开，因为无法验证开发者」</summary><p>客户端暂未做 Apple 公证。到「系统设置 → 隐私与安全性」，在页面底部点击「仍要打开」，再确认一次即可。完整步骤见 <Link href="/docs/install#mac-unsigned">安装与故障排查</Link>。</p></details>
          <details><summary>macOS 提示「已损坏，无法打开，请移到废纸篓」</summary><p>这是未签名应用被隔离属性拦截的常见提示，不代表文件损坏。把应用拖进「应用程序」后，右键（或按住 Control 点击）选择「打开」，或按文档执行一次去隔离命令。</p></details>
          <details><summary>Windows 提示「Windows 已保护你的电脑」</summary><p>安装包暂未做代码签名。点击「更多信息」→「仍要运行」即可。若被安全软件拦截，请把安装包加入信任或排除项。</p></details>
          <details><summary>Windows 安装后打开是白屏或直接退出</summary><p>多数是缺少 Microsoft Edge WebView2 运行时。安装微软官方的 WebView2 Runtime 后重新打开即可，详见 <Link href="/docs/install#windows">安装与故障排查</Link>。</p></details>
          <details><summary>试用怎么领取，多久开始计时？</summary><p>用邮箱注册后自动发放 3 天试用激活码，从该激活码首次激活时开始计算，而不是从注册时开始。</p></details>
          <details><summary>提示激活码已绑定其他设备</summary><p>一个激活码只能绑定一台设备。换机请在 <Link href="/account#device-transfer">订单查询 → 换机申请</Link> 提交订单号与激活码，管理员审核通过后原设备自动失效，在新设备输入同一激活码即可继续使用剩余天数。</p></details>
        </div>
      </section>

      <section className="docs-section" id="detect">
        <h2>识别与复核</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>支持哪些文件格式？</summary><p>当前支持 .docx、.txt、.md、.markdown，单个文件最大 800MB。PDF、扫描件、图片暂不支持。</p></details>
          <details><summary>有些公司名没被识别出来怎么办？</summary><p>在「智能识别与补充词」里按「公司|公司全称」逐行补充，或保持「本地词性智能识别」开启后重新识别。补充词会参与下一次识别。</p></details>
          <details><summary>识别错了，能不能直接取消？</summary><p>可以。在复核页取消对应条目（单条或整类），预览与导出会立即按取消后的结果计算。</p></details>
          <details><summary>白名单和补充敏感词写了同一个词会怎样？</summary><p>白名单优先级最高，重复时按「不脱敏」处理。输入框下方会提示冲突，删掉多余的白名单行即可恢复脱敏。</p></details>
          <details><summary>搜索框搜的是什么？</summary><p>只搜索敏感词本身，不匹配类别名和上下文，避免出现无法解释的命中。</p></details>
        </div>
      </section>

      <section className="docs-section" id="export">
        <h2>导出与还原</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>导出的文件在哪？</summary><p>导出完成后会显示完整保存路径，也可以在导出历史里找到本机任务记录。</p></details>
          <details><summary>星号遮盖可以还原吗？</summary><p>不可以。只有假名替换会生成加密映射，还原时必须同时提供映射文件与口令。</p></details>
          <details><summary>改了策略需要重新识别吗？</summary><p>改策略或强度不需要重新识别，重新预览导出即可；改补充词或白名单需要重新识别。</p></details>
          <details><summary>映射文件丢了还能还原吗？</summary><p>不能。映射文件是还原的唯一凭据，请与成品分开妥善保存，不要随成品一起发给对方。</p></details>
        </div>
      </section>

      <section className="docs-section" id="privacy">
        <h2>隐私与安全</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>文档会上传到你们的服务器吗？</summary><p>不会。识别、预览、导出与还原都在本机完成，本地服务只监听 127.0.0.1。可以断网验证全流程。</p></details>
          <details><summary>授权校验会读取文档内容吗？</summary><p>不会。授权只校验订单与机器码，不涉及文档内容。</p></details>
          <details><summary>任务文件会一直留在电脑上吗？</summary><p>任务文件保存在本机任务目录，24 小时后自动清理。敏感项目建议处理完手动清理。</p></details>
        </div>
      </section>

      <section className="docs-section" id="buy">
        <h2>购买与授权</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>买断还是订阅？</summary><p>我们采用订阅制，按 1 / 3 / 6 / 12 个月购买。到期需续费才能继续使用；当前价格以购买页为准。</p></details>
          <details><summary>可以开发票吗？</summary><p>可以。个人抬头开具电子普通发票；单位抬头（企业或个体工商户）可选电子普通发票或增值税专用发票。申请时需先选择抬头类型，再选择发票类型，规则见 <Link href="/docs/orders#invoice">订单服务</Link>。</p></details>
          <details><summary>能退款吗？</summary><p>未使用的激活码可在付款后 7 天内通过个人中心自助申请，超过 7 天不再受理退款。</p></details>
          <details><summary>双设备套餐怎么算？</summary><p>一份订单提供两个独立激活码，分别绑定一台设备，不是同一个码绑定两台。</p></details>
        </div>
      </section>

      <section className="docs-section" id="contact">
        <h2>还没解决？</h2>
        <p>发送邮件至 <a className="docs-inline-link" href="mailto:15340997323@189.cn">15340997323@189.cn</a>，或登录后使用 <Link href="/feedback">意见反馈</Link>。请附客户端版本、系统版本与完整错误提示，不要发送真实文档内容。</p>
      </section>
    </>
  );
}
