"use strict";
// Only display events reported by the server. No simulated percentage or guessed ETA.
const stageNames={verifying:"Сверка выводов с источниками",correcting_analysis:"Уточнение спорных выводов",queued:"Подготовка",discovering:"Состав материалов",reading:"Чтение правил",requirements:"Требования и доступные данные",examples:"Примеры и ограничения",consistency:"Согласованность источников",adjudicating:"Проверка найденных замечаний",reasoning:"Выбор следующего действия",checking:"Проверка таблиц",repairing:"Создание черновика",measuring:"Расчёт baseline",tool_complete:"Результат инструмента",finished:"Выполнение завершено",failed:"Выполнение остановлено"};
function runProgressData(job, busy, startedAt, now=Date.now()){
  if(job ? job.state!=='running' : !busy)return null;
  const stage=job?.stage||'queued';
  const start=job?.created_at ? job.created_at*1000 : startedAt||now;
  const elapsed=Math.max(0,Math.floor((now-start)/1000));
  const events=[];
  for(const event of job?.events||[]){
    const label=stageNames[event.stage];
    if(label && events[events.length-1]!==label)events.push(label);
  }
  const description=stage==='queued'?'Создаём запуск и фиксируем версию материалов.':
    stage==='repairing'?'Готовим отдельную копию с разрешёнными правками и проверяем её.':
    ['verifying','adjudicating','correcting_analysis'].includes(stage)?'Проверяем основания и цитаты. Результат появится после завершения проверки.':
    'Агент обрабатывает материалы. Ответ модели может занять несколько минут; статус обновляется автоматически.';
  return {title:stageNames[stage]||'Проверка выполняется',description,
    elapsed:Math.floor(elapsed/60)+':'+String(elapsed%60).padStart(2,'0'),events:events.slice(-4),
    toolCount:(job?.events||[]).filter(e=>e.event).length};
}
if(typeof module!=='undefined')module.exports={runProgressData};
