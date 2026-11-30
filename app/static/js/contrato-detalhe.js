// Contrato: corrigir o número original e a data do contrato no próprio lugar.
// (Antes ficava dentro de app/templates/locacoes_detalhe.html; foi para um arquivo próprio na Fase 6.)
(function(){
  var btn = document.getElementById('btn-editar-numero');
  var titulo = document.getElementById('titulo-numero');
  var form = document.getElementById('form-numero-original');
  var input = document.getElementById('input-numero-original');
  if(!btn) return;

  btn.addEventListener('click', function(){
    titulo.style.display = 'none';
    btn.style.display = 'none';
    form.style.display = 'block';
    input.focus();
    input.select();
  });

  function cancelar(){
    form.style.display = 'none';
    titulo.style.display = '';
    btn.style.display = '';
  }

  input.addEventListener('keydown', function(ev){
    if(ev.key === 'Enter'){ ev.preventDefault(); form.requestSubmit(); }
    if(ev.key === 'Escape'){ input.value = input.defaultValue; cancelar(); }
  });

  input.addEventListener('blur', function(){
    if(input.value.trim() && input.value !== input.defaultValue){
      form.requestSubmit();
    } else {
      input.value = input.defaultValue;
      cancelar();
    }
  });
})();

// corrigir a data do contrato: o lápis ao lado da data abre o campo de data
(function(){
  var btn = document.getElementById('btn-editar-data');
  var texto = document.getElementById('texto-data-evento');
  var form = document.getElementById('form-data-evento');
  var input = document.getElementById('input-data-evento');
  var cancelar = document.getElementById('btn-cancelar-data');
  if(!btn || !form) return;
  function abrir(){ texto.style.display = 'none'; btn.style.display = 'none'; form.style.display = 'flex'; input.focus(); }
  function fechar(){ form.style.display = 'none'; texto.style.display = ''; btn.style.display = ''; input.value = input.defaultValue; }
  btn.addEventListener('click', abrir);
  cancelar.addEventListener('click', fechar);
  input.addEventListener('keydown', function(ev){ if(ev.key === 'Escape'){ ev.preventDefault(); fechar(); } });
})();
