// Lista de contratos: período personalizado.
// (Antes ficava dentro de app/templates/locacoes_lista.html; foi para um arquivo próprio na Fase 6.)
function onPeriodoChange(valor) {
  var custom = document.getElementById('periodo-custom');
  if (valor === 'personalizado') {
    custom.style.display = 'flex';
  } else {
    custom.style.display = 'none';
    custom.querySelector('[name="periodo_inicio"]').value = '';
    custom.querySelector('[name="periodo_fim"]').value = '';
    custom.closest('form').submit();
  }
}

// o campo "Período" do filtro (data-filtro-periodo) chama onPeriodoChange(valor) ao mudar
document.querySelectorAll('[data-filtro-periodo]').forEach(function(campo){
  campo.addEventListener('change', function(){ onPeriodoChange(campo.value); });
});
