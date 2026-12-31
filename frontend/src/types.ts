export const MAX_IMAGES = 9;
export type Scene = "general" | "chat" | "travel" | "event";
export const platforms = {
  none: "通用检查",
  wechat: "微信聊天",
  moments: "微信朋友圈",
  xhs: "小红书",
  douyin: "抖音",
  weibo: "微博",
  bili: "哔哩哔哩",
  article: "公众号",
  team: "工作群与邮件",
  ocean: "巨量广告",
  other: "其他平台",
};
export type Platform = keyof typeof platforms;
export type Intent = {
  platform: Platform;
  scene: Scene;
  scope: "private" | "default" | "limited" | "public";
  focus: string[];
  note: string;
};
export type Media = {
  reference?: boolean;
  id: string;
  name: string;
  width: number;
  height: number;
};
export type Box = [number, number, number, number];
export type MaskStyle = "solid" | "mosaic" | "blur";
export type Finding = {
  id: string;
  label: string;
  category: string;
  group: string;
  box: Box | null;
  mask_box?: Box;
  mask_parts?: Box[];
  kind?: string;
  art?: string;
  part_art?: string[];
  part_styles?: MaskStyle[];
  reference?: string;
  can_sync?: boolean;
  stale?: boolean;
  children?: string[];
  mask_style?: MaskStyle;
  span: [number, number] | null;
  target: string;
  decision: string;
  high: boolean;
  priority: boolean;
  masked: string;
  reason: string;
  impact: string;
  uncertainty: string;
};
export type Task = {
  id: string;
  state: string;
  original_view: boolean;
  revision: number;
  expires: number;
  text: string;
  intent: Intent;
  media: Media[];
  findings: Finding[];
  sharing_tip?: string;
  rules: {
    id: string;
    target: string;
    source: string;
    title: string;
    advice: string;
    url: string;
    reviewed: string;
    evidence: string[];
    related: string[];
  }[];
  coverage: {
    target: string;
    tool: string;
    label: string;
    status: string;
    message: string;
  }[];
  blocked: string[];
  acks: { id: string; label: string }[];
  progress: string;
  problem: {
    message: string;
    target?: string;
    finding_id?: string;
    span?: [number, number];
  } | null;
  theme: string | null;
  can_undo_all: boolean;
  history: Record<string, [boolean, boolean]>;
  files: string[];
};
export type DraftFile = {
  key: string;
  name: string;
  url: string;
  file?: File;
  id?: string;
  originalUrl?: string;
  originalFile?: File;
  originalId?: string;
  cropped?: boolean;
  error?: string;
  checking?: boolean;
};
export const defaults: Intent = {
  scene: "general",
  platform: "none",
  scope: "default",
  focus: [],
  note: "",
};
export const decisions: Record<string, string> = {
  PENDING: "待处理",
  PARTIAL: "局部复核",
  MASK: "已处理",
  KEEP: "已保留",
  FALSE_POSITIVE: "已标误报",
};
export const scenes: Record<Scene, string> = {
  general: "通用体检",
  chat: "聊天截图",
  travel: "旅行打卡",
  event: "活动物料",
};
export const focusLabels: Record<string, string> = {
  contacts: "联系方式",
  documents: "证件信息",
  finance: "财务信息",
  business: "商业信息",
  people: "头像与人脸",
  location: "位置",
};
export const targetName = (t: Task, target: string) =>
  target === "TEXT"
    ? "正文"
    : "图 " + (t.media.findIndex((m) => m.id === target) + 1);
export const base = (t: Task) => "/v1/tasks/" + t.id;
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public index?: number,
  ) {
    super(message);
  }
}
export async function api<T>(
  url: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const body =
    data instanceof FormData
      ? data
      : data === undefined
        ? undefined
        : JSON.stringify(data);
  const res = await fetch(url, {
    method,
    headers: {
      "X-Local-Action": "review",
      ...(body && !(body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body,
  });
  if (!res.ok) {
    const d = (await res.json().catch(() => ({}))).detail;
    throw new ApiError(
      res.status,
      typeof d === "string" ? d : d?.message || "本地服务未能完成请求",
      d?.index,
    );
  }
  return res.json();
}
