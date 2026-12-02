// Telefon maydoni: "+998" o'zgarmas, undan keyin faqat 9 ta raqam ("+998 90 123 45 67").
(function () {
  const PREFIX = "998";
  function format(digits) {
    const d = digits.slice(0, 9);
    const parts = [d.slice(0, 2), d.slice(2, 5), d.slice(5, 7), d.slice(7, 9)].filter(Boolean);
    return "+998" + (parts.length ? " " + parts.join(" ") : " ");
  }
  function localDigits(value) {
    let d = value.replace(/\D/g, "");
    if (d.startsWith(PREFIX)) d = d.slice(PREFIX.length);
    return d.slice(0, 9);
  }
  document.querySelectorAll("input[data-phone]").forEach(function (el) {
    el.setAttribute("maxlength", "17");
    el.value = format(localDigits(el.value));
    el.addEventListener("input", function () {
      el.value = format(localDigits(el.value));
    });
    el.addEventListener("paste", function (e) {
      e.preventDefault();
      const text = (e.clipboardData || window.clipboardData).getData("text");
      el.value = format(localDigits(text));
    });
    el.addEventListener("keydown", function (e) {
      // "+998 " qismini o'chirib bo'lmaydi
      const caret = el.selectionStart;
      if ((e.key === "Backspace" && caret <= 5 && el.selectionEnd <= 5) || (e.key === "Delete" && caret < 5)) {
        e.preventDefault();
      }
    });
    el.addEventListener("focus", function () {
      setTimeout(function () { el.setSelectionRange(el.value.length, el.value.length); }, 0);
    });
  });
})();
