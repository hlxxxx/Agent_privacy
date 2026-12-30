"""Local review prompts. Rules are scoped to the cited products, not verdicts."""

import re

PLATFORMS = {
    "none": "通用检查",
    "wechat": "微信聊天",
    "moments": "微信朋友圈",
    "xhs": "小红书",
    "douyin": "抖音",
    "weibo": "微博",
    "bili": "哔哩哔哩",
    "article": "公众号",
    "team": "工作群与邮件",
    "ocean": "巨量广告",
    "other": "其他平台",
}
TIPS = {
    "wechat": "私聊和群聊均可能被转发，请核对聊天双方的头像、昵称和联系方式。",
    "moments": "确认可见范围，留意合照中的人脸、住址和实时位置。",
    "weibo": "检查转发截图、评论区用户名与位置，避免暴露他人的联系方式。",
    "article": "复查文章配图、引用截图与二维码，确认展示范围和授权。",
    "bili": "留意封面、字幕、评论和账号信息。这里只检查静态图片与正文。",
    "team": "核对收件范围，检查项目名称、报价、客户信息和后台截图。",
    "other": "按接收人和传播范围核对身份、位置与业务信息。",
}
REVIEWED = "2026-12-30"
PERSONAL = {
    "name",
    "id",
    "phone",
    "address",
    "identity",
    "email",
    "qq",
    "wechat",
    "avatar",
    "face",
    "nickname",
    "gps",
    "signature",
    "certificate",
    "parcel",
    "title",
}
MONEY = {"statement", "bank", "card", "amount"}
PORTRAIT = {"avatar", "face", "identity", "certificate"}
CLAIMS = re.compile(
    r"一键(?:完成|生成|合成|导出|解决)|快速(?:合成|导出)|秒(?:出|过|杀全网)|保证(?:通过|有效|获利)|(?:百分之百|100[%％])|永久免费|全网第一|零风险|绝对安全|包过|最强"
)

# A match is a reason to ask a user to check evidence. No network requests are made.
SOURCES = {
    "xhs": [
        (
            "发布素材的权利",
            "小红书专业号服务协议 5.4",
            "https://agree.xiaohongshu.com/h5/terms/ZXXY20220316001/-1",
            PORTRAIT | {"company", "contract", "seal", "signature"},
            "专业号发布前请核实肖像、合同或品牌素材的使用权限，普通笔记仅供参考。",
        ),
        (
            "个人信息与肖像",
            "小红书电商 · 买手内容 13.2.7、16.1–16.2",
            "https://school.xiaohongshu.com/rule/detail/18/119975",
            PERSONAL | MONEY,
            "买手内容需尊重他人隐私与肖像权益。请核实展示许可或隐藏可识别信息。普通笔记仅供参考。",
        ),
    ],
    "douyin": [
        (
            "个人资料与隐私",
            "抖音社区自律公约 · 隐私及个人信息",
            "https://www.douyin.com/rule/policy",
            PERSONAL,
            "请核实他人身份、联系方式和位置的披露依据。未获许可且无合理依据时应移除。",
        ),
        (
            "财务信息",
            "抖音社区自律公约 · 财务信息",
            "https://www.douyin.com/rule/policy",
            MONEY,
            "请检查账单、收付款记录和银行卡信息是否涉及他人未公开的财务资料。",
        ),
        (
            "宣传与标题",
            "抖音用户服务协议 4.3（1）",
            "https://www.douyin.com/draft/douyin_agreement/douyin_agreement_user.html?id=6773906068725565448",
            None,
            "请比对标题、演示步骤和实际效果，删去无法由正文支持的夸张承诺。",
        ),
    ],
    "ocean": [
        (
            "肖像与素材授权",
            "巨量广告开户指引 3.3",
            "https://support.oceanengine.com/support/content/128060",
            PORTRAIT,
            "出现肖像或证件示例。请核对肖像许可、素材来源和投放范围，按适用要求准备证明或替换样张。",
        ),
        (
            "数据来源与展示权限",
            "巨量广告开户指引 3.3",
            "https://support.oceanengine.com/support/content/128060",
            MONEY | {"company", "contract", "seal"},
            "请区分演示数据与真实记录，核对使用范围。涉及数据来源证明时请准备相应材料。",
        ),
        (
            "产品效果表述",
            "巨量广告 · 用户体验类风险规则",
            "https://support.oceanengine.com/support/content/137617?spaceId=171",
            None,
            "发现效果表述，请按真实操作验证。可将“一键生成”改为具体的操作步骤，仅保留可证实的效果。",
        ),
    ],
}


def checks(t):
    out = []
    for number, (title, source, url, kinds, advice) in enumerate(
        SOURCES.get(t.intent.platform, [])
    ):
        for target in [m["id"] for m in t.media] + (["TEXT"] if t.text else []):
            fields = [
                f
                for f in t.findings
                if f["target"] == target and kinds and f["category"] in kinds
            ]
            hits = []
            if kinds is None:
                lines = (
                    [t.text]
                    if target == "TEXT"
                    else [s for _, s, _ in t.blocks.get(target, [])]
                )
                hits = list(
                    dict.fromkeys(m.group() for s in lines for m in CLAIMS.finditer(s))
                )[:4]
            if not fields and not hits:
                continue
            out.append(
                dict(
                    id=f"policy-{number}-{target}",
                    target=target,
                    title=title,
                    source=source,
                    url=url,
                    reviewed=REVIEWED,
                    advice=advice,
                    evidence=hits or list(dict.fromkeys(f["label"] for f in fields)),
                    related=[f["id"] for f in fields],
                )
            )
    return out
