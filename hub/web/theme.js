// Carregado no <head> (sem módulo) para aplicar o tema antes da primeira pintura.
(function () {
  try {
    var saved = localStorage.getItem("hub-theme");
    if (saved === "light" || saved === "dark") document.documentElement.setAttribute("data-theme", saved);
  } catch (e) { /* storage bloqueado: segue o sistema */ }
})();
