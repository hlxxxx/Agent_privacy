"""Shared review rules. Rectangles are integer, half-open normalized-image coordinates."""

from collections import Counter
from datetime import date
import hashlib
import json
import re
import secrets

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

SCENES = {
    "general": "通用体检",
    "chat": "聊天截图",
    "travel": "旅行打卡",
    "event": "活动物料",
}
LABEL = {
    "phone": "手机号",
    "id": "身份证号",
    "bank": "银行卡号",
    "email": "邮箱",
    "wechat": "微信号",
    "qq": "QQ 号",
    "parcel": "快递单号",
    "tax_id": "统一税号",
    "address": "详细住址",
    "face": "人脸",
    "qr": "二维码",
    "gps": "定位元数据",
    "exif": "拍摄元数据",
    "avatar": "头像",
    "nickname": "邻近昵称",
    "title": "聊天标题",
    "name": "姓名",
    "manual": "手动遮挡",
    "identity": "身份证区域",
    "id_details": "证件资料栏",
    "ledger_tail": "金额列末尾",
    "card": "银行卡区域",
    "certificate": "证书区域",
    "contract": "合同区域",
    "seal": "疑似印章",
    "signature": "签名内容",
    "statement": "财务明细区域",
    "amount": "交易金额",
    "company": "企业名称",
    "business_id": "业务编号",
    "business": "业务信息",
    "replica": "嵌套图片",
}
HIGH = {"gps", "id", "bank", "phone", "address", "face", "identity", "id_details", "card", "replica", "statement", "seal", "signature"}
META = {"gps", "exif"}
COLOR = (33, 45, 40)
MASK_STYLES = ("solid", "mosaic", "blur")
BASE = ("metadata.inspect", "ocr.detect", "pii.scan", "visual.face", "visual.qr")
TOOLS = {
    **dict(
        zip(
            BASE,
            ("拍摄元数据", "图片文字识别", "敏感信息匹配", "人脸定位", "二维码定位"),
        )
    ),
    "layout.chat_candidates": "微信浅色布局",
    "visual.documents": "证件与财务细节",
    "visual.links": "跨图关联",
}
GROUPS = {
    "contacts": {"phone", "email", "wechat", "qq", "id", "bank", "parcel", "tax_id"},
    "people": {"face", "avatar", "nickname", "title", "name"},
    "location": {"gps", "address"},
    "documents": {"identity", "id_details", "id", "certificate", "signature", "card", "bank"},
    "finance": {"statement", "ledger_tail", "amount", "card", "bank"},
    "business": {"company", "business", "business_id", "contract", "seal", "tax_id"},
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Intent(Strict):
    scene: Literal["general", "chat", "travel", "event"] = "general"
    scope: Literal["default", "private", "limited", "public"] = "default"
    platform: Literal["none", "wechat", "moments", "xhs", "douyin", "weibo", "bili", "article", "team", "ocean", "other"] = "none"
    focus: list[Literal["contacts", "people", "location", "documents", "finance", "business"]] = Field(
        default_factory=list, max_length=6
    )
    note: str = Field(default="", max_length=120)


def uid():
    return secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def expanded(box, width, height):
    x, y, r, b = box
    return [max(0, x - 4), max(0, y - 4), min(width, r + 4), min(height, b + 4)]


def intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def finding(
    category, target="TEXT", *, box=None, span=None, value="", group=None, mask_style=None
):
    i = uid()
    masked = (
        (value[:3] + "••••" + value[-2:])
        if value and category in {"phone", "bank", "id", "tax_id"}
        else LABEL[category] + "候选"
    )
    default_style = "mosaic" if category in {"face", "avatar"} else "solid"
    style = mask_style if mask_style in MASK_STYLES else default_style
    return dict(
        id=i,
        category=category,
        label=LABEL[category],
        target=target,
        box=box,
        original_box=box,
        span=span,
        masked=masked,
        mask_style=style,
        group=group or i,
        high=category in HIGH,
        decision="MASK" if category in META | {"manual"} else "PENDING",
    )


SURNAMES = (
    "(?:欧阳|上官|司徒|诸葛|东方|皇甫|令狐|慕容|司马|夏侯|宇文|长孙|公孙|轩辕|司空|闻人|赫连|尉迟|"
    "[赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎"
    "鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆"
    "萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林"
    "刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯管卢莫经房裘缪解应宗丁宣邓郁单杭洪包诸左石崔吉钮龚程邢滑裴陆荣翁"
    "荀羊惠甄曲家封储靳松井段富巫乌焦巴弓牧山谷车侯全班仰秋仲伊宫宁仇暴甘厉祖武符刘景詹束龙叶幸司韶黎薄"
    "印宿白怀蒲索咸籍赖卓屠蒙池乔阴能苍双闻莘党翟谭贡劳姬申扶堵冉宰雍桑桂牛寿通边扈燕冀浦尚农温别庄晏柴"
    "瞿阎充慕连茹习艾鱼容向古易慎戈廖庾居衡步都耿满弘匡国文寇广禄东欧沃利蔚越隆师巩聂晁敖融冷辛阚那简饶"
    "空曾毋沙鞠须丰巢关相查后荆红游竺权盖益桓公])"
)
NAME_PREFIX_RE = re.compile(
    r"(?:姓名|名字|开票人|收款人|复核人?|制单人?|经办人|审核人?|审批人?|申请人?|签字|签名|联系人|收件人|寄件人|户名|法人|法定代表人|委托人|授权人|签署人)[\s：:]+([\u4e00-\u9fff]{2,4}(?:·[\u4e00-\u9fff]{2,6})?)"
)
NAME_ROLE_RE = re.compile(
    rf"(?:我是|组织者|负责人|发起人|主理人|联系人|开票人|收款人|经办人|复核人|制单人|审核人|申请人)[\s：:]*({SURNAMES}[\u4e00-\u9fff]{{1,2}}(?:·[\u4e00-\u9fff]{{2,6}})?)"
)
COMPOUND_SURNAMES = {
    "欧阳", "上官", "司徒", "诸葛", "东方", "皇甫", "令狐", "慕容", "司马",
    "夏侯", "宇文", "长孙", "公孙", "轩辕", "司空", "闻人", "赫连", "尉迟",
}
NAME_STOP_CHARS = set("的了和与及跟或把被给向")
TITLE_FOLLOWERS = {
    "老师", "同学", "同事", "先生", "女士", "小姐", "经理", "主任", "教授",
    "医生", "师傅", "同志", "院长", "校长", "部长", "局长", "处长", "科长",
    "组长", "队长", "博士", "硕士",
}
_NAME_BOUNDARY = "|".join(sorted(TITLE_FOLLOWERS, key=len, reverse=True))
NAME_TOKEN_RE = re.compile(
    rf"(?:(?<![\u4e00-\u9fff])|(?<=[和与及跟或]))({SURNAMES}[\u4e00-\u9fff]{{1,2}})(?:(?![\u4e00-\u9fff])|(?=(?:{_NAME_BOUNDARY}|[的了和与及跟或向给被把])))"
)
ADDR_LEAD_RE = re.compile(
    r"^(?:(?:办公|联系|收货|家庭|详细)?(?:地址|住址)(?:是|为|在)|住在|位于|在)"
)
NON_NAME_SUFFIX = set("区省市县镇村路街道巷号楼室院店厂部局处科组队网站点版型费率额量数年日时分秒群表图单据票款项书场厅馆")
NON_NAME_WORDS = {
    "公司", "有限", "集团", "同学", "老师", "先生", "女士", "小姐", "经理", "主任",
    "教授", "医生", "师傅", "公园", "广场", "医院", "学校", "大学", "银行", "科技",
    "信息", "文化", "传媒", "咨询", "服务", "中心", "记录", "安排", "集合", "讨论",
    "测试", "示例", "截图", "正文", "图片", "手机", "电话", "地址", "邮箱", "微信",
    "单号", "账号", "密码", "发票", "电子", "专用", "合计", "金额", "税额", "名称",
    "备注", "日期", "项目", "单位", "支付", "订单", "水单", "提供", "谢谢", "大家",
    "你好", "今天", "明天", "昨天", "周末", "周一", "周二", "周三", "周四", "周五",
    "周六", "周日", "周天", "高新", "高兴", "高级", "高速", "高校", "高度", "高原",
    "高低", "高中", "高一", "高二", "高三", "白色", "白天", "白纸", "黄金", "金色",
    "方向", "方面", "方式", "方案", "方法", "平安", "安全", "平常", "平均", "平时",
    "正常", "一致", "统一", "全部", "完全", "部分", "可能", "必须", "应该", "非常",
    "经常", "常常", "马上", "中国", "北京", "上海", "广州", "深圳", "杭州", "武汉",
    "成都", "南京", "西安", "联络", "联系", "确认", "取消", "返回", "关闭", "保存",
    "删除", "移除", "替换", "修改", "扫描", "导出", "下载", "复制", "清理", "复核",
    "保留", "隐藏", "遮挡", "明朝", "明白", "明显", "明确", "明日", "明年", "宋代",
    "唐朝", "唐诗", "汉朝", "秦朝", "周朝", "清朝", "清代", "清明", "夏至", "立秋",
    "立冬", "立春", "立夏", "历史", "和平", "自然", "自由", "森林", "海洋", "江河",
    "公路", "田野", "城市", "家庭", "家长", "家人", "人员", "人物", "人民", "人类",
    "工作", "生活", "学习", "问题", "情况", "结果", "内容", "原因", "时间", "地方",
    "东西", "事情", "条件", "规则", "标准", "范围", "状态", "过程", "系统", "工具",
    "平台", "界面", "功能", "高新区", "北京市", "上海市", "广州市", "深圳市", "杭州市",
    "工作日", "休息日", "联系人", "开票人", "收款人", "经办人", "复核人", "制单人",
    "审核人", "申请人", "身份证", "支付宝", "信用卡", "储蓄卡", "二维码", "增值税",
    "左转", "右转", "文字", "文档", "文案", "证书", "合同",
    "银行卡", "签名", "签章", "盖章", "列表",
    "税率表", "电子票", "组织者", "志愿者", "负责人",
    "本月", "上月", "下月", "当月", "次月", "年月", "岁月", "满月", "正月",
    "东方", "西方", "南方", "北方", "东南", "东北", "西南", "西北",
    "东方明珠", "东方财富", "东方航空", "东方卫视",
    "全世界", "高质量", "高标准", "高效率", "高水平",
    *COMPOUND_SURNAMES,
}
NON_NAME_TAIL_WORDS = ("公司", "有限", "集团", "同学", "老师", "先生", "女士", "小姐", "经理", "主任", "公园", "广场", "医院", "学校", "大学", "银行", "中心", "记录", "安排", "集合", "系统", "平台")


def _trim_name_span(text, a, b):
    value = text[a:b]
    if "·" in value:
        return a, b
    surname_len = 2 if value[:2] in COMPOUND_SURNAMES else 1
    while b - a > surname_len + 1:
        if b - a - 2 >= surname_len + 1 and text[b - 2 : b] in TITLE_FOLLOWERS:
            b -= 2
        elif text[b - 1 : b + 1] in TITLE_FOLLOWERS or text[b - 1] in NAME_STOP_CHARS:
            b -= 1
        else:
            break
    return a, b


def is_plausible_name(value, *, allow_two_char=False):
    if "·" in value:
        return True
    if len(value) == 2 and not allow_two_char:
        return False
    if value.startswith(("相信", "通过", "比如", "如果", "其中", "同时", "当然", "还有")):
        return False
    if value in NON_NAME_WORDS:
        return False
    if value[-1] in NON_NAME_SUFFIX:
        return False
    if value.endswith(NON_NAME_TAIL_WORDS):
        return False
    if value.startswith(("星期", "周一", "周二", "周三", "周四", "周五", "周六", "周日", "周天")):
        return False
    return True


PATTERNS = [
    (k, re.compile(pattern, re.I))
    for k, pattern in [
        (
            "id",
            r"(?<![0-9])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dX])(?!\d)",
        ),
        (
            "tax_id",
            r"(?:纳税人识别号|统一社会信用代码|统一税号|税号)[\s：:]*([0-9A-Z]{15,20})",
        ),
        (
            "tax_id",
            r"(?<![0-9A-Z])([159Y][1239]\d{6}[0-9A-HJ-NPQRTUWXY]{10})(?![0-9A-Z])",
        ),
        ("parcel", r"(?:快递(?:单号)?|运单(?:号)?|物流单号)[\s：:#]*([A-Z\d-]{7,30})"),
        ("qq", r"(?:QQ(?:号|号码)?)[\s：:]*([1-9]\d{4,11})(?!\d)"),
        ("wechat", r"(?:微信(?:号|ID)?|WeChat|wxid)[\s：:]*([A-Z\d][A-Z\d_-]{4,30})"),
        ("email", r"([\w.+-]+@[\w.-]+\.[A-Z]{2,24})"),
        ("phone", r"(?<!\d)((?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4})(?!\d)"),
        ("business_id", r"(?:素材|广告|计划|账户|客户|项目|订单|合同|商户)\s*(?:ID|编号|编码|号)\s*[:：#]?\s*([A-Z0-9][A-Z0-9_-]{3,}(?:\.{2,}|…+)?)"),
        ("business", r"(?:项目名称|客户名称|广告账户|广告主名称|投放账号|抖音号|定向人群)\s*[:：]\s*(?!请选择|请输入|未填写|未选择|暂无|【|\[)([^\s，。；,;]{2,40})"),
        ("signature", r"(?:签名|签字|签署人)\s*[:：]\s*(?!请输入|未签)([\u4e00-\u9fff]{2,6})"),
        ("company", r"([\u4e00-\u9fffA-Za-z*＊]{2,30}?(?:股份有限公司|有限责任公司|有限公司|集团公司))"),
        ("amount", r"(?:收入|支出|余额|交易金额|付款金额|转账|实付|日预算|消费金额|消耗|预算|金额|到账)\s*[:：]?\s*((?:[¥￥$][ \t]*)?\d+(?:,\d{3})*(?:\.\d{1,2})?(?:[ \t]*万?元)?)"),
        ("amount", r"([¥￥]\s*\d[\d,]*\.\d{2})"),
        ("bank", r"(?<!\d)((?:\d[ -]?){12,18}\d)(?!\d)"),
        (
            "address",
            r"([\u4e00-\u9fff]{2,24}(?:街道|大道|大街|路|街|巷|弄)\s*(?:[甲乙丙丁]?\s*)?\d{1,5}\s*号(?:院)?(?:\s*(?:[\u4e00-\u9fffA-Za-z0-9-]{1,12}\s*(?:栋|幢|座|号楼|楼|单元|室|层|广场|大厦|中心|花园|小区)))*)",
        ),
        (
            "address",
            r"([\u4e00-\u9fff]{2,16}(?:花园|小区|家园|公寓|新村|雅苑|名邸|公馆|大厦|广场|中心|园区|科技园|产业园|社区)\s*(?:\d{1,3}\s*期\s*)?(?:(?:[A-Za-z]\s*座|\d{1,5}\s*(?:栋|幢|座|号楼|楼|单元|室|层))\s*){1,4})",
        ),
    ]
]


def scan_text(text, *, short_ocr=False):
    hits = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            a, b = match.span(1)
            value = match[1]
            if kind == "company":
                prefix = re.match(r"(?:就职于|我在|来自|所属公司|单位名称|公司名称|任职于|客户为|客户是|甲方|乙方)", value)
                if prefix and b-a-prefix.end() >= 6:
                    a += prefix.end()
                    value = text[a:b]
            if kind == "address":
                lead = ADDR_LEAD_RE.match(value)
                if lead:
                    a += lead.end()
                trimmed = value[a - match.start(1) :].rstrip()
                b = a + len(trimmed)
                value = text[a:b]
            if a >= b or any(a < f["span"][1] and b > f["span"][0] for f in hits):
                continue
            if kind == "amount" and len(re.sub(r"\D","",value))>=13:
                continue
            if kind == "bank" and not 13 <= len(re.sub(r"\D", "", value)) <= 19:
                continue
            if kind == "id":
                try:
                    date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
                except ValueError:
                    continue
                # Keep structurally plausible numbers visible even if the check digit is mistyped.
            hits.append(finding(kind, span=[a, b], value=value))
    for pattern in (NAME_PREFIX_RE, NAME_ROLE_RE):
        for match in pattern.finditer(text):
            a, b = _trim_name_span(text, *match.span(1))
            if any(a < f["span"][1] and b > f["span"][0] for f in hits):
                continue
            value = text[a:b]
            if is_plausible_name(value, allow_two_char=True):
                hits.append(finding("name", span=[a, b], value=value))
    for match in NAME_TOKEN_RE.finditer(text):
        a, b = _trim_name_span(text, *match.span(1))
        if any(a < f["span"][1] and b > f["span"][0] for f in hits):
            continue
        value = text[a:b]
        if is_plausible_name(value, allow_two_char=short_ocr):
            hits.append(finding("name", span=[a, b], value=value))
    return sorted(hits, key=lambda f: f["span"][0])


CLAUSE_DELIMS = set("，。；！？、,\n;!?【】[]")


def _clause_anchor(f, text):
    a, b = f["span"]
    i = a
    while i > max(0, a - 32) and text[i - 1] not in CLAUSE_DELIMS:
        i -= 1
    j = b
    while j < min(len(text), b + 32) and text[j] not in CLAUSE_DELIMS:
        j += 1
    left = text[i:a].strip()
    right = text[b:j].strip()
    if not left and not right:
        return None
    return (f["category"], text[a:b], left, right)


def inherit_text(old, before, after):
    hits = scan_text(after)

    def key(f, text):
        a, b = f["span"]
        return f["category"], text[a:b]

    # Inherit directly when a value is globally unique; for repeated values require full clause label identity.
    anchors = (
        lambda f, s: key(f, s),
        _clause_anchor,
    )
    tables = []
    for anchor in anchors:
        old_keys = [anchor(f, before) for f in old]
        new_keys = [anchor(f, after) for f in hits]
        tables.append(
            (
                anchor,
                Counter(k for k in old_keys if k is not None),
                Counter(k for k in new_keys if k is not None),
                {k: f for k, f in zip(old_keys, old) if k is not None},
            )
        )
    used = set()
    for f in hits:
        for anchor, old_counts, new_counts, prev in tables:
            k = anchor(f, after)
            if k is not None and old_counts[k] == new_counts[k] == 1:
                source = prev[k]
                if source["id"] not in used:
                    used.add(source["id"])
                    f.update({s: source[s] for s in ("id", "decision", "group")})
                    break
    return hits


def caption_output(text, findings):
    parts, allowed = [], {}
    pos = length = 0
    for f in sorted(
        (v for v in findings if v["target"] == "TEXT"), key=lambda v: v["span"][0]
    ):
        a, b = f["span"]
        parts.append(text[pos:a])
        length += a - pos
        value = "[" + f["label"] + "已隐藏]" if f["decision"] == "MASK" else text[a:b]
        if f["decision"] in ("KEEP", "FALSE_POSITIVE"):
            allowed[(length, length + len(value), f["category"])] = f["id"]
        parts.append(value)
        length += len(value)
        pos = b
    return "".join(parts) + text[pos:], allowed


def describe(f, intent):
    cat = f["category"]
    if cat in META:
        reason, impact, uncertainty = (
            "文件属性可透露拍摄地点、设备或时间。",
            "生成副本时清除拍摄属性，画面保持原样。",
            "来自文件标签，画面内的地标仍需目视检查。",
        )
    elif cat in {"face", "avatar", "nickname", "title", "name"}:
        reason, impact, uncertainty = (
            "此处可能暴露人物身份或社交关系。",
            "遮挡所选区域，保留周围内容。",
            "仅定位外观、姓名或版式候选，身份与授权情况需自行核对。",
        )
    elif cat == "qr":
        reason, impact, uncertainty = (
            "扫码可能访问邀请、联系或付款入口。",
            "遮挡后此区域的二维码将无法正常识别。",
            "仅定位二维码，未读取或访问其内容。",
        )
    elif cat == "manual":
        reason, impact, uncertainty = (
            "此区域由你主动标记。",
            "在导出图上绘制实心遮挡。",
            "请检查边缘是否包含全部目标。",
        )
    else:
        reason = "该格式可能暴露住址、联系方式或关联账户。"
        impact = (
            "替换为类别占位符。"
            if f["target"] == "TEXT"
            else "遮挡文字所在区域，邻近文字可能受影响。"
        )
        uncertainty = "按文字格式匹配，示例数据或识别误差可能产生误报。"
    guidance = {
        "id_details": "证件版式提示此栏可能包含生日、性别和住址。小字不一定能完整读出。",
        "ledger_tail": "金额列下方还有低对比度内容。请检查末行，不能据此确认具体金额。",
        "identity": "证件上可能同时有住址、照片与号码。来源不明时建议整块遮挡或换用演示样张。",
        "card": "请核对卡面号码、姓名与有效期。需要展示功能时可使用演示卡。",
        "certificate": "核对证书上的肖像、编号与姓名。示例图片也应确认来源。",
        "contract": "合同可能露出签约主体、印章与金额，建议换用无真实资料的样张。",
        "signature": "请核对签署人是否允许在本次范围内展示签名。",
        "seal": "检测到圆形红色图案。请放大确认是否包含机构名称或印章。",
        "statement": "检测到流水或账单结构。请核对交易内容与金额，必要时换用示例数据。",
        "amount": "金额可能暴露收支或预算。请区分公开价格与私人交易。",
        "company": "请确认是否允许显示企业名称，打星号后也可能通过上下文识别。",
        "business_id": "此处可能是业务编号，即使只显示了一部分也请核对分享范围。",
        "business": "请确认接收方是否需要查看项目、账号或定向信息。",
        "replica": "在另一张图里找到了相似画面。请对照原图核实，尤其注意缩小后的证件与小字。",
    }
    if cat in guidance:
        reason = guidance[cat]
        impact = "可只遮挡敏感部分，保留周围的功能说明。" if f["box"] else "用类别占位符替换这段内容。"
        uncertainty = "按局部图像或文字线索推测，需确认实际范围、数据真伪及授权。"
    if intent.note and cat not in META:
        impact += " 请对照保留备注核对范围。"
    if intent.scope == "public":
        reason += " 公开发布后可被转发。"
    preferred = set().union(*(GROUPS[k] for k in intent.focus))
    if intent.scene == "travel":
        preferred |= GROUPS["location"]
    if intent.scene == "event":
        preferred |= GROUPS["people"] | GROUPS["contacts"] | GROUPS["business"]
    if intent.scope == "public":
        preferred |= GROUPS["people"] | GROUPS["location"] | GROUPS["finance"] | GROUPS["documents"]
    return dict(
        reason=reason, impact=impact, uncertainty=uncertainty, priority=cat in preferred
    )
