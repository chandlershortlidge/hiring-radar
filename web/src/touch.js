// A phone or tablet: a screen whose main pointer cannot hover (HIR-797). A tap there also
// fires the mouse events a hover box listens for, and nothing ever fires the "pointer
// left", so a hover box would stay on screen. Menus also behave a little differently
// there: a pick closes them, and a tap outside only closes them.
export function cannotHover() {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(hover: none)").matches;
}
