// SAST plant, negative: safe forms of the same operations. Never built.
export function Preview({ text }: { text: string }) {
  return <div>{text}</div>;
}

export function show(el: HTMLElement, msg: string, url: string, data: string) {
  el.textContent = msg;
  JSON.parse(data);
  window.open(url, "_blank", "noopener,noreferrer");
  window.location.href = "/login";
  window.location.href = "/api/login?next=" + encodeURIComponent(url);
  window.location.href = `/auth?next=${encodeURIComponent(url)}`;
  window.parent.postMessage({ msg }, window.location.origin);
}
