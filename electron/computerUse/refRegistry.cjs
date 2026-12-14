/**
 * 控件引用(`e12`)跨帧稳定(ADR 0123 P3)。
 *
 * P1 的 ref 是「这一帧控件树里的第几行」,每拍一帧都重新编号:模型刚记住 e5 是搜索框,下一帧 e5 就成了别的东西。
 * 现在每个界面(Mosael 主窗口 / 一个应用的 pid)有一张登记表:**元素的身份 → ref**。同一个元素在后面的帧里还是
 * 同一个 ref;执行时按身份在当前的控件树里找回它、用它现在的位置 —— 挪了、滚了照样点得中,消失了(或改了名)才失效。
 *
 * 身份 = `AXIdentifier`(应用给控件起的名字,有就用)或「角色 + 标题」,再加上**同一个基底里的第几个**。
 * 标识不一定唯一:备忘录给列表里每一格都用同一个(它更像「复用标识」),不带序号就会一帧里好几个控件同一个 ref。
 * 不用树里的路径:旁边多出一行,路径就全变了。
 */

/** 每个界面最多记多少个元素;超了先忘最久没出现的那个。 */
const MAX_REFS_PER_SURFACE = 2000;

/**
 * 一串元素(按树的顺序)→ 各自的身份。`nameOf` 取「标题」:AX 元素是 `title`,Mosael 的 DOM 元素是 `name`。
 */
function identities(elements, nameOf = (element) => element.title) {
  const seen = new Map();
  return elements.map((element) => {
    const base = element.identifier ? `#${element.identifier}` : `${element.role || ""}|${nameOf(element) || ""}`;
    const nth = seen.get(base) ?? 0;
    seen.set(base, nth + 1);
    return `${base}|${nth}`;
  });
}

class RefRegistry {
  constructor({ maxPerSurface = MAX_REFS_PER_SURFACE } = {}) {
    this.maxPerSurface = maxPerSurface;
    this.surfaces = new Map();
  }

  /** 这一帧里这些身份各自的 ref。认得的沿用,新的拿下一个号;号只增不减,不会把旧号发给别的元素。 */
  assign(surfaceKey, keys) {
    let surface = this.surfaces.get(surfaceKey);
    if (!surface) {
      surface = { next: 1, refs: new Map() };
      this.surfaces.set(surfaceKey, surface);
    }
    const refs = keys.map((key) => {
      let ref = surface.refs.get(key);
      if (ref) surface.refs.delete(key);
      else ref = `e${surface.next++}`;
      surface.refs.set(key, ref);
      return ref;
    });
    while (surface.refs.size > this.maxPerSurface) surface.refs.delete(surface.refs.keys().next().value);
    return refs;
  }
}

module.exports = { RefRegistry, identities, MAX_REFS_PER_SURFACE };
