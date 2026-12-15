// SAST plant: XSS sinks and code from strings (FR-003 xss). Never built.
export function Preview({ html }: { html: string }) {
  return <div dangerouslySetInnerHTML={{ __html: html }} />; // PLANT: xss-dangerously-set-inner-html
}

export function show(el: HTMLElement, msg: string, url: string, code: string) {
  el.innerHTML = msg; // PLANT: xss-inner-html-assign
  document.write(msg); // PLANT: xss-document-write
  eval(code); // PLANT: code-eval
  window.open(url, "_blank"); // PLANT: window-open-no-noopener
  window.location.href = url; // PLANT: location-assign-variable
  window.parent.postMessage({ msg }, "*"); // PLANT: postmessage-wildcard
}
