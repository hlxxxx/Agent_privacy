export type Scene = "general" | "chat" | "travel" | "event";
export type Intent = {
  scene: Scene;
  scope: "default" | "limited" | "public";
  focus: string[];
  note: string;
};
export type Media = { id: string; name: string; width: number; height: number };
export type Box = [number, number, number, number];
export type MaskStyle = "solid" | "mosaic" | "blur";
export type Finding = {
  id: string;
  label: string;
  category: string;
  group: string;
  box: Box | null;
  mask_box?: Box;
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
  scope: "default",
  focus: [],
  note: "",
};
export const decisions: Record<string, string> = {
  PENDING: "待处理",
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
  contacts: "联系方式与证件",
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
