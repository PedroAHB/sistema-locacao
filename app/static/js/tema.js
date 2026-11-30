// Aplica o tema salvo (claro/escuro) antes da página desenhar, para não piscar. Fica no <head>, sem adiar.
// (Antes ficava dentro de app/templates/base.html; foi para um arquivo próprio na Fase 6.)
// aplica o tema salvo antes da página desenhar, pra não piscar claro-depois-escuro
(function(){
  try {
    if (localStorage.getItem('tema_locacao') === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
    }
  } catch (e) {}
})();
