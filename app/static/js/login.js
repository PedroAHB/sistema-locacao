// Tela de entrada: trava o botão enquanto entra.
// (Antes ficava dentro de app/templates/login.html; foi para um arquivo próprio na Fase 6.)
    document.querySelector('form').addEventListener('submit', function(ev){
      var btn = ev.target.querySelector('button[type="submit"]');
      if(btn){ btn.disabled = true; btn.textContent = 'Entrando...'; }
    });
  
