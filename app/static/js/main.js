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

  // Reveal cards gently as they enter the viewport. Content stays visible without JS or reduced motion.
  // Every authored data-reveal element must be observed. A narrow class allowlist
  // left newly-added routine and library cards permanently transparent on mobile.
  const revealTargets = document.querySelectorAll(
    "[data-reveal], .welcome-section, .public-hero, .public-subject, .stat-card, .panel, .action-card, .page-heading, .student-month-card, .fee-row-card, .student-profile-card"
  );
  if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.body.classList.add("motion-ready");
    revealTargets.forEach((element) => element.setAttribute("data-reveal", ""));
    const observer = new IntersectionObserver((entries, currentObserver) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          currentObserver.unobserve(entry.target);
        }
      });
    }, { threshold: 0.08, rootMargin: "0px 0px -24px 0px" });
    revealTargets.forEach((element) => observer.observe(element));
  }

  const todayLabel = document.getElementById("todayLabel");
  if (todayLabel) {
    todayLabel.textContent = new Intl.DateTimeFormat("en-IN", {
      weekday: "short", day: "2-digit", month: "short", year: "numeric"
    }).format(new Date()).toUpperCase();
  }
})();
