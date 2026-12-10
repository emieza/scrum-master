// Small interface helpers shared by every page: toasts, dialogs and the
// collapsible navigation. No dependencies.
(function () {
  "use strict";

  // Shows a short message in the corner of the screen.
  function toast(message, type) {
    var host = document.getElementById("toasts");
    if (!host) {
      return;
    }
    var el = document.createElement("div");
    el.className = "toast" + (type === "error" ? " error" : "");
    el.textContent = message;
    host.appendChild(el);
    setTimeout(function () {
      el.remove();
    }, type === "error" ? 6000 : 3500);
  }

  // Opens a <dialog class="modal">. `onClose` runs once when it closes,
  // whatever closed it (button, Escape or a click outside).
  function openModal(dialog, onClose) {
    if (!dialog || dialog.open) {
      return;
    }
    if (onClose) {
      dialog.addEventListener("close", onClose, { once: true });
    }
    dialog.showModal();
  }

  function closeModal(dialog) {
    if (dialog && dialog.open) {
      dialog.close();
    }
  }

  document.addEventListener("submit", function (event) {
    var form = event.target.closest("[data-confirm]");
    if (form && !window.confirm(form.getAttribute("data-confirm"))) {
      event.preventDefault();
    }
  });

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-modal-open]");
    if (opener) {
      event.preventDefault();
      openModal(document.getElementById(opener.getAttribute("data-modal-open")));
      return;
    }
    var closer = event.target.closest("[data-modal-close]");
    if (closer) {
      event.preventDefault();
      closeModal(closer.closest("dialog"));
      return;
    }
    // A click on the backdrop lands on the <dialog> element itself.
    if (event.target.matches && event.target.matches("dialog.modal")) {
      closeModal(event.target);
    }
  });

  document.addEventListener("DOMContentLoaded", function () {
    var toggle = document.querySelector("[data-nav-toggle]");
    var panel = document.getElementById("nav-panel");
    if (toggle && panel) {
      toggle.addEventListener("click", function () {
        var open = panel.classList.toggle("open");
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
  });

  // Keeps the header of a wide table in view. Such a table sits in a box
  // that scrolls sideways, which cannot use "sticky" against the page: once
  // the header has scrolled out, it is pushed down by the distance it would
  // be hidden (--stick), just under the top bar, down to the last row.
  // `strip` picks the part of the header that stays (all of it when left out).
  function stickyHeader(table, strip) {
    if (!table || !table.tHead || !table.tBodies.length) {
      return;
    }
    var head = table.tHead;
    var bar = document.querySelector(".topbar");

    function stick() {
      var from = strip ? head.querySelector(strip) : null;
      var kept = from ? head.getBoundingClientRect().height - (from.offsetTop - 6) : head.offsetHeight;
      var under = bar ? bar.getBoundingClientRect().bottom : 0;
      var hidden = under - (table.getBoundingClientRect().top + head.offsetHeight - kept);
      var last = table.tBodies[0].lastElementChild;
      var most = table.offsetHeight - head.offsetHeight - (last ? last.offsetHeight : 0);
      var shift = Math.max(0, Math.min(hidden, most));
      table.style.setProperty("--stick", Math.round(shift) + "px");
      table.classList.toggle("stuck", shift > 0);
    }

    var frame = null;
    function schedule() {
      if (frame === null) {
        frame = requestAnimationFrame(function () {
          frame = null;
          stick();
        });
      }
    }
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    stick();
  }

  window.UI = { toast: toast, openModal: openModal, closeModal: closeModal, stickyHeader: stickyHeader };
})();
