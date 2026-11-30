// Equipamento: painéis das unidades e o botão de controle de horímetro.
// (Antes ficava dentro de app/templates/equipamentos_form.html; foi para um arquivo próprio na Fase 6.)
(function(){
  document.querySelectorAll('[data-abrir-painel]').forEach(function(btn){
    btn.addEventListener('click', function(){
      var alvo = document.querySelector('[data-painel="' + btn.dataset.abrirPainel + '"]');
      if(!alvo) return;
      var abrir = alvo.hidden;
      document.querySelectorAll('[data-unidade="' + alvo.dataset.unidade + '"]').forEach(function(p){ p.hidden = true; });
      alvo.hidden = !abrir;
      if(abrir){ var campo = alvo.querySelector('input'); if(campo) campo.focus(); }
    });
  });
  document.querySelectorAll('[data-fechar-painel]').forEach(function(btn){
    btn.addEventListener('click', function(){ btn.closest('tr').hidden = true; });
  });
  // "Controlar horímetro" da unidade nova: um botão que liga/desliga a caixa escondida (que é o que vai no formulário)
  var chkHorimetroNova = document.getElementById('chk-horimetro-nova');
  var btnHorimetroNova = document.getElementById('btn-horimetro-nova');
  var campoHorimetroNova = document.getElementById('campo-horimetro-nova');
  if(chkHorimetroNova && btnHorimetroNova){
    function mostrarHorimetroNova(){
      btnHorimetroNova.setAttribute('aria-pressed', chkHorimetroNova.checked ? 'true' : 'false');
      campoHorimetroNova.style.display = chkHorimetroNova.checked ? '' : 'none';
    }
    btnHorimetroNova.addEventListener('click', function(){
      chkHorimetroNova.checked = !chkHorimetroNova.checked;
      mostrarHorimetroNova();
      if(chkHorimetroNova.checked) campoHorimetroNova.focus();
    });
    mostrarHorimetroNova();
  }
})();
