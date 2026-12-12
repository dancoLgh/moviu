// This small script runs in the head so a saved override applies before first paint.
(() => {
  const key = "moviu.theme";
  const palette = document.getElementById("dark-palette");
  const system = window.matchMedia(palette.media);
  const chromeColor = document.querySelector('meta[name="theme-color"]');
  let preference = "system";
  let picker;

  function apply(value) {
    preference = value === "light" || value === "dark" ? value : "system";
    const dark = preference === "system" ? system.matches : preference === "dark";
    palette.media = preference === "system" ? system.media : dark ? "all" : "not all";
    chromeColor.content = dark ? "#0c1321" : "#ffffff";
    if (!picker) return;
    const trigger = picker.querySelector(".theme-trigger");
    for (const option of picker.querySelectorAll("[data-theme-option]")) {
      const active = option.dataset.themeOption === preference;
      option.setAttribute("aria-pressed", String(active));
      if (active) {
        trigger.title = "Apariencia · " + option.textContent.trim();
        trigger.setAttribute("aria-label", trigger.title);
      }
    }
  }

  try {
    apply(localStorage.getItem(key));
  } catch {
    apply("system");
  }
  const followSystem = () => apply(preference);
  if (system.addEventListener) system.addEventListener("change", followSystem);
  else system.addListener(followSystem);
  window.addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) apply(event.newValue);
  });

  document.addEventListener("DOMContentLoaded", () => {
    picker = document.querySelector("[data-theme-picker]");
    const trigger = picker.querySelector(".theme-trigger");
    const group = picker.querySelector(".theme-options");
    const options = Array.from(group.querySelectorAll("[data-theme-option]"));

    function setOpen(open, restoreFocus = false) {
      group.hidden = !open;
      trigger.setAttribute("aria-expanded", String(open));
      if (open) group.querySelector('[aria-pressed="true"]').focus();
      else if (restoreFocus) trigger.focus();
    }

    trigger.addEventListener("click", () => setOpen(group.hidden));
    options.forEach((option) => {
      option.addEventListener("click", () => {
        apply(option.dataset.themeOption);
        try {
          if (preference === "system") localStorage.removeItem(key);
          else localStorage.setItem(key, preference);
        } catch {
          // Storage can be disabled. Keep this choice for the current page.
        }
        setOpen(false, true);
      });
    });
    picker.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !group.hidden) {
        setOpen(false, true);
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (group.hidden) return setOpen(true);
        const delta = event.key === "ArrowDown" ? 1 : -1;
        options[(options.indexOf(document.activeElement) + delta + options.length) % options.length].focus();
      }
    });
    document.addEventListener("click", (event) => {
      if (!picker.contains(event.target)) setOpen(false);
    });
    picker.addEventListener("focusout", (event) => {
      if (event.relatedTarget && !picker.contains(event.relatedTarget)) setOpen(false);
    });
    apply(preference);
    picker.hidden = false;
  });
})();
