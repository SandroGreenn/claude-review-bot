// Montagem de DOM sem innerHTML: todo texto vindo da API entra por textContent.

export function h(tag, attrs = {}, children = []) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "hidden") {
      el.hidden = Boolean(value);
    } else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2), value);
    } else if (value === true) {
      el.setAttribute(key, "");
    } else {
      el.setAttribute(key, String(value));
    }
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) append(el, child);
    else el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/** Link externo seguro: só http(s), abre em nova aba sem opener. */
export function extLink(href, text, attrs = {}) {
  if (!href || !/^https?:\/\//i.test(href)) return h("span", attrs, text);
  return h("a", { href, target: "_blank", rel: "noopener noreferrer", ...attrs }, text);
}
