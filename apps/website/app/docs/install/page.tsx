import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "安装与故障排查",
  description: "遂新脱敏安装说明与故障排查：macOS 未签名应用的 Gatekeeper 提示处理、Windows SmartScreen 与 WebView2 依赖、激活失败、识别与导出异常。",
};

export default function InstallPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">安装与故障排查</span>
        <h1>安装与常见报错处理</h1>
        <p>客户端尚未做代码签名与 Apple 公证，macOS 与 Windows 首次安装都会出现系统安全提示。这些提示属于预期行为，按下面的步骤放行即可。</p>
        <div className="docs-header-actions">
          <Link className="btn btn-accent" href="/download">下载客户端</Link>
          <Link className="btn btn-outline-blue" href="/docs/faq">查看常见问题</Link>
        </div>
      </header>

      <section className="docs-section" id="before">
        <h2>安装前确认</h2>
        <ul>
          <li>系统要求：macOS 11 及以上；Windows 10 64 位及以上。</li>
          <li>磁盘空间：建议预留 2GB 以上，首次启动会把内置识别模型解压到用户目录。</li>
          <li>建议把应用安装到「应用程序」（macOS）或默认安装目录（Windows），不要直接在压缩包或安装镜像里运行。</li>
          <li>安装过程不需要联网，激活与授权同步需要联网。</li>
        </ul>
      </section>

      <section className="docs-section" id="mac-unsigned">
        <h2>macOS：未签名应用的处理</h2>
        <p>因为安装包未做 Apple 公证，系统会拦住第一次启动。按提示放行一次后，后续可正常双击打开。</p>
        <h3>情况一：提示「无法打开，因为 Apple 无法检查其是否包含恶意软件」</h3>
        <ol>
          <li>点「完成」关闭提示（不要点「移到废纸篓」）。</li>
          <li>打开「系统设置 → 隐私与安全性」，向下找到被拦截的应用提示。</li>
          <li>点击「仍要打开」，输入开机密码确认。</li>
          <li>再次双击应用，在弹窗中选择「打开」。</li>
        </ol>
        <h3>情况二：提示「已损坏，无法打开，你应该将它移到废纸篓」</h3>
        <p>这是下载隔离属性（quarantine）导致的常见提示，不代表安装包损坏。可以依次尝试：</p>
        <ol>
          <li>把 <code>BidRedact.app</code> 拖进「应用程序」文件夹；</li>
          <li>在应用上右键（或按住 Control 点击）→「打开」→ 再点「打开」；</li>
          <li>若仍被拦截，打开「终端」执行一次去隔离命令（把路径替换为实际应用路径）：</li>
        </ol>
        <p><code>xattr -dr com.apple.quarantine /Applications/BidRedact.app</code></p>
        <div className="docs-note">
          <b>这条命令做了什么？</b>
          <p>它只移除该应用的「来自网络下载」标记，不会修改系统安全策略，也不会关闭 Gatekeeper。如果公司电脑由 IT 统一管理（MDM），可能禁止运行未签名应用，需要管理员放行。</p>
        </div>
        <h3>其他 macOS 现象</h3>
        <ul>
          <li><b>首次启动较慢</b>：首次运行需要解压识别模型，等待十几秒到一分钟属正常，请勿重复双击。</li>
          <li><b>提示需要 Rosetta</b>：Apple 芯片机型若安装的是 Intel 版本，按系统提示安装 Rosetta 2 即可。</li>
          <li><b>窗口空白</b>：先完全退出再重开；仍空白请确认系统版本不低于 macOS 11。</li>
        </ul>
      </section>

      <section className="docs-section" id="windows">
        <h2>Windows：SmartScreen 与运行依赖</h2>
        <h3>情况一：提示「Windows 已保护你的电脑」</h3>
        <ol>
          <li>点击提示框中的「更多信息」。</li>
          <li>点击「仍要运行」，继续安装。</li>
        </ol>
        <p>出现该提示是因为安装包未做代码签名，系统无法识别发布者，并不代表文件有风险。</p>
        <h3>情况二：安全软件报毒或被拦截</h3>
        <ul>
          <li>把安装包与安装目录加入安全软件的信任区或排除项后重新安装。</li>
          <li>部分安全软件会拦截「未知发布者」的安装程序，允许本次操作即可。</li>
          <li>安装时如提示「未知发布者」，选择「是」继续。</li>
        </ul>
        <h3>情况三：安装后打不开、白屏或闪退</h3>
        <p>客户端界面依赖 Microsoft Edge WebView2 运行时。Windows 11 通常自带，部分 Windows 10 需要手动安装。</p>
        <ol>
          <li>到微软官网下载「Microsoft Edge WebView2 Runtime」（Evergreen 版）并安装。</li>
          <li>安装完成后重新打开客户端。</li>
          <li>若仍打不开，尝试以管理员身份运行一次，或把安装目录加入安全软件排除项。</li>
        </ol>
        <div className="docs-note">
          <b>建议不要改动安装路径</b>
          <p>含特殊字符或受同步软件（如 OneDrive）管理的目录可能导致启动异常。使用默认安装目录最稳妥。</p>
        </div>
      </section>

      <section className="docs-section" id="activation">
        <h2>激活失败</h2>
        <ul>
          <li><b>提示激活码无效</b>：核对是否复制完整、是否属于当前订单；激活码不区分大小写，首尾空格会自动忽略。</li>
          <li><b>提示已绑定其他设备</b>：一个码只能绑定一台设备。换机请在 <Link href="/account#device-transfer">订单查询 → 换机申请</Link> 提交订单号与激活码，审核通过后原设备自动失效。</li>
          <li><b>提示授权已过期</b>：到个人中心核对订阅到期时间，续费后在客户端重新同步授权。</li>
          <li><b>一直停在激活中</b>：检查网络与系统时间是否正确，关闭代理后重试。</li>
        </ul>
        <p>仍无法激活时见 <Link href="/docs/support">授权与支持</Link>，或直接联系支持邮箱。</p>
      </section>

      <section className="docs-section" id="runtime">
        <h2>识别与导出的异常</h2>
        <ul>
          <li><b>识别很慢或卡住</b>：长文档与大量表格会明显占用内存，建议关闭其他大型程序；8GB 内存机型处理数百页文档时请耐心等待。</li>
          <li><b>提示文件格式不支持</b>：只支持 .docx、.txt、.md、.markdown。PDF 请先用办公软件转成 Word 文本。</li>
          <li><b>导出失败</b>：确认目标目录可写、文件未被 Word 占用；含宏或加密的文档建议另存为普通 .docx 后重试。</li>
          <li><b>导出后格式变化</b>：假名替换会改变字符长度，可能引起换行与分页变化；需要保持版式时对相应类别改用等长遮盖。</li>
          <li><b>还原失败</b>：确认映射文件与成品来自同一次导出，且口令输入正确。</li>
        </ul>
      </section>

      <section className="docs-section" id="feedback">
        <h2>问题反馈需要提供什么</h2>
        <ul>
          <li>客户端版本号、操作系统版本与问题发生时间。</li>
          <li>完整的提示文字（可直接复制粘贴；<b>意见反馈表单只支持文字，不能上传图片</b>）。</li>
          <li>操作步骤：从哪一步开始、点了什么、期望结果与实际结果。</li>
          <li>授权问题附订单号与激活码即可，<b>不要发送文档内容、映射文件或口令</b>。</li>
        </ul>
        <p>文字反馈请用 <Link href="/feedback">意见反馈</Link>；如需补充截图，请发送邮件至 <a className="docs-inline-link" href="mailto:15340997323@189.cn">15340997323@189.cn</a>（截图同样不要包含真实文档内容）。</p>
      </section>
    </>
  );
}
