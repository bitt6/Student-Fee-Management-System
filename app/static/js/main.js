(() => {
  "use strict";
  const sidebar = document.getElementById("sidebar");
  const scrim = document.getElementById("mobileScrim");
  const openButton = document.getElementById("openMenu");
  const closeButton = document.getElementById("closeMenu");

  const setMenuOpen = (isOpen) => {
    if (!sidebar || !scrim) return;
    sidebar.classList.toggle("is-open", isOpen);
    scrim.classList.toggle("is-visible", isOpen);
  };

  openButton?.addEventListener("click", () => setMenuOpen(true));
  closeButton?.addEventListener("click", () => setMenuOpen(false));
  scrim?.addEventListener("click", () => setMenuOpen(false));

  document.querySelectorAll(".side-nav a").forEach((link) => {
    link.addEventListener("click", () => {
      document.querySelectorAll(".side-nav a").forEach((item) => item.classList.remove("active"));
      link.classList.add("active");
      setMenuOpen(false);
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const message = form.dataset.confirm || "Are you sure?";
      if (!window.confirm(message)) event.preventDefault();
    });
  });

  const todayLabel = document.getElementById("todayLabel");
  if (todayLabel) {
    todayLabel.textContent = new Intl.DateTimeFormat("en-IN", {
      weekday: "short", day: "2-digit", month: "short", year: "numeric"
    }).format(new Date()).toUpperCase();
  }
})();
