'use strict';
document.querySelectorAll('[data-back]').forEach(button=>button.addEventListener('click',()=>history.back()));
const sourceKind=document.getElementById('source-kind');
if(sourceKind){const sync=()=>{document.getElementById('csv-field').hidden=sourceKind.value!=='csv';};sourceKind.addEventListener('change',sync);sync();}
const chartData=document.getElementById('chart-data');
if(chartData&&typeof Chart!=='undefined'){
 const data=JSON.parse(chartData.dataset.chart);
 Chart.defaults.font.family='-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
 Chart.defaults.font.size=10;Chart.defaults.color='#7b8d7c';
 const make=(id,type,labels,values,label,max)=>{const el=document.getElementById(id);if(!el)return;new Chart(el,{type,data:{labels,datasets:[{label,data:values,borderColor:'#537f5e',backgroundColor:type==='bar'?'#a8bfa2':'#72977015',borderWidth:2,pointBackgroundColor:'#557a53',pointRadius:4,tension:.2,fill:type==='radar'}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:type==='radar'?{r:{min:0,max:5,ticks:{stepSize:1,backdropColor:'transparent'},grid:{color:'#e5ebe2'},angleLines:{color:'#e5ebe2'}}}:{y:{beginAtZero:true,...(max?{max}:{}),grid:{color:'#edf1e9'}},x:{grid:{display:false}}}}});};
 if(data.areas)make('areasChart','radar',data.areas.map(a=>a.code),data.areas.map(a=>a.value),'Средний балл',5);
 if(data.maturity)make('maturityChart','line',data.maturity.labels,data.maturity.values,'M',5);
 if(data.ecology){make('ecologyChart','line',data.ecology.labels,data.ecology.values,'I',1);make('volumeChart','line',data.ecology.labels,data.ecology.volumes,'Объём, МБ');}
 if(data.distribution)make('distributionChart','bar',Object.keys(data.distribution),Object.values(data.distribution),'Объём, МБ');
}
