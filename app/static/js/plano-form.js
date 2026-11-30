// Plano preventivo: unidades do equipamento escolhido.
// (Antes ficava dentro de app/templates/manutencao_plano_form.html; foi para um arquivo próprio na Fase 6.)
(function(){
  var DADOS = JSON.parse(document.getElementById("dados-da-pagina").textContent);
  var UNIDADES = DADOS.unidades;
  var PRESET_UNIDADE = DADOS.unidadeInicial;
  var selEquip = document.getElementById('sel-equip'), selUnid = document.getElementById('sel-unidade');
  var campoUnid = document.getElementById('campo-unidade');
  function fmt(v){ return v == null ? 'sem leitura' : Number(v).toLocaleString('pt-BR', {maximumFractionDigits: 1}) + ' h'; }
  function atualizar(){
    var lista = UNIDADES[selEquip.value] || [];
    campoUnid.style.display = lista.length ? '' : 'none';
    selUnid.required = lista.length > 0;
    selUnid.innerHTML = '<option value="">Selecione a unidade…</option>';
    lista.forEach(function(u){
      var o = document.createElement('option'); o.value = u.id;
      o.textContent = u.patrimonio + (u.horimetro_ativo ? ' — horímetro ' + fmt(u.horimetro_atual) : ' — sem horímetro');
      if(PRESET_UNIDADE === u.id) o.selected = true;
      selUnid.appendChild(o);
    });
  }
  selEquip.addEventListener('change', function(){ PRESET_UNIDADE = null; atualizar(); });
  atualizar();
})();
