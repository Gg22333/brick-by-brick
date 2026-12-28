(function () {
  "use strict";

  var doc = document.documentElement;
  var languageKey = "b2b-site-lang";
  var themeKey = "b2b-site-theme";
  var titles = {
    en: "brick-by-brick v3.0.0 — Modular Lite/Heavy Execution Kernel",
    zh: "brick-by-brick v3.0.0 — 轻核零依赖 + 重能力分块自由插拔"
  };

  function readStoredLanguage() {
    try {
      var value = window.localStorage.getItem(languageKey);
      return value === "zh" || value === "en" ? value : "en";
    } catch (error) {
      return "en";
    }
  }

  function setLanguage(language, persist) {
    if (language !== "en" && language !== "zh") {
      return;
    }
    doc.dataset.lang = language;
    doc.lang = language === "zh" ? "zh-CN" : "en";
    document.title = titles[language];
    document.querySelectorAll("[data-lang-btn]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.langBtn === language));
    });
    updateThemeToggleLabel();
    if (persist) {
      try {
        window.localStorage.setItem(languageKey, language);
      } catch (error) {
        /* file:// contexts may block storage; the switch still works in memory */
      }
    }
  }

  setLanguage(readStoredLanguage(), false);

  document.querySelectorAll("[data-lang-btn]").forEach(function (button) {
    button.addEventListener("click", function () {
      setLanguage(button.dataset.langBtn, true);
    });
  });

  function readStoredTheme() {
    try {
      var value = window.localStorage.getItem(themeKey);
      return value === "dark" || value === "light" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function currentTheme() {
    return doc.dataset.theme === "dark" ? "dark" : "light";
  }

  function updateThemeToggleLabel() {
    var theme = currentTheme();
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      var zh = doc.dataset.lang === "zh";
      var label;
      if (zh) {
        label = theme === "dark" ? "切换到浅色模式" : "切换到深色模式";
      } else {
        label = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
      }
      button.setAttribute("aria-pressed", String(theme === "dark"));
      button.setAttribute("aria-label", label);
      button.setAttribute("title", label);
    });
  }

  function setTheme(theme, persist) {
    if (theme !== "light" && theme !== "dark") {
      return;
    }
    doc.dataset.theme = theme;
    updateThemeToggleLabel();
    if (persist) {
      try {
        window.localStorage.setItem(themeKey, theme);
      } catch (error) {
        /* file:// contexts may block storage; the theme still works in memory */
      }
    }
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      setTheme(currentTheme() === "dark" ? "light" : "dark", true);
    });
  });

  if (!readStoredTheme() && window.matchMedia) {
    var colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
    var onColorSchemeChange = function (event) {
      if (!readStoredTheme()) {
        setTheme(event.matches ? "dark" : "light", false);
      }
    };
    if (colorScheme.addEventListener) {
      colorScheme.addEventListener("change", onColorSchemeChange);
    } else if (colorScheme.addListener) {
      colorScheme.addListener(onColorSchemeChange);
    }
  }

  var navToggle = document.querySelector(".nav-toggle");
  var primaryNav = document.getElementById("primary-nav");

  function closeNav() {
    if (!primaryNav || !navToggle) {
      return;
    }
    primaryNav.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
  }

  if (navToggle && primaryNav) {
    navToggle.addEventListener("click", function () {
      var isOpen = primaryNav.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(isOpen));
    });
    primaryNav.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", closeNav);
    });
  }

  window.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      closeNav();
    }
  });

  function fallbackCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.focus();
    area.select();
    var copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    document.body.removeChild(area);
    return copied;
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return fallbackCopy(text);
        }
      );
    }
    return Promise.resolve(fallbackCopy(text));
  }

  document.querySelectorAll("[data-copy-target]").forEach(function (button) {
    var resetTimer = null;
    var originalMarkup = button.innerHTML;
    button.addEventListener("click", function () {
      var target = document.getElementById(button.dataset.copyTarget);
      if (!target) {
        return;
      }
      var text = (target.innerText || target.textContent || "").trim();
      if (!text) {
        return;
      }
      copyText(text).then(function (ok) {
        if (!ok) {
          return;
        }
        if (resetTimer) {
          window.clearTimeout(resetTimer);
        }
        button.textContent = doc.dataset.lang === "zh" ? "已复制" : "Copied";
        button.classList.add("is-copied");
        resetTimer = window.setTimeout(function () {
          button.innerHTML = originalMarkup;
          button.classList.remove("is-copied");
        }, 1600);
      });
    });
  });

  function initTabs(tabList) {
    var buttons = Array.prototype.slice.call(tabList.querySelectorAll('[role="tab"]'));
    if (!buttons.length) {
      return;
    }
    var panels = buttons
      .map(function (button) {
        return document.getElementById(button.getAttribute("aria-controls"));
      })
      .filter(Boolean);

    function activate(panelId, focusButton) {
      buttons.forEach(function (button) {
        var selected = button.getAttribute("aria-controls") === panelId;
        button.setAttribute("aria-selected", String(selected));
        button.tabIndex = selected ? 0 : -1;
        if (selected && focusButton) {
          button.focus();
        }
      });
      panels.forEach(function (panel) {
        panel.hidden = panel.id !== panelId;
      });
    }

    buttons.forEach(function (button, index) {
      button.addEventListener("click", function () {
        activate(button.getAttribute("aria-controls"), false);
      });
      button.addEventListener("keydown", function (event) {
        var nextIndex = -1;
        if (event.key === "ArrowRight" || event.key === "ArrowDown") {
          nextIndex = (index + 1) % buttons.length;
        } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
          nextIndex = (index - 1 + buttons.length) % buttons.length;
        } else if (event.key === "Home") {
          nextIndex = 0;
        } else if (event.key === "End") {
          nextIndex = buttons.length - 1;
        }
        if (nextIndex >= 0) {
          event.preventDefault();
          activate(buttons[nextIndex].getAttribute("aria-controls"), true);
        }
      });
    });

    var initial = buttons.find(function (button) {
      return button.getAttribute("aria-selected") === "true";
    }) || buttons[0];
    activate(initial.getAttribute("aria-controls"), false);
  }

  document.querySelectorAll("[data-tablist]").forEach(initTabs);
})();

