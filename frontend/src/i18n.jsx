import { createContext, useContext, useMemo, useState } from 'react';
import { loadLocal, saveLocal } from './api.js';

const en = {
  app: 'TUFU AI Reel Studio', tagline: 'Local AI reel creation · English / ខ្មែរ',
  nav_dashboard: 'Dashboard', nav_create: 'Create', nav_projects: 'Projects', nav_media: 'Media library',
  nav_batch: 'Batch', nav_calendar: 'Calendar', nav_system: 'System', nav_brand: 'Brand kit',
  mode_text: 'Text to Reel', mode_text_d: 'Write or generate a script; visuals from your images or local templates.',
  mode_image: 'Image to Reel', mode_image_d: 'Animate your photos with pan/zoom, transitions, voice and captions.',
  mode_long: 'Long Video to Reels', mode_long_d: 'Find highlight clips in a long video and reframe them vertically.',
  start: 'Start', next: 'Next', back: 'Back', cancel: 'Cancel', retry: 'Retry', delete: 'Delete', save: 'Save',
  close: 'Close', download: 'Download', download_zip: 'Download ZIP', duplicate: 'Render again', open_editor: 'Open in editor',
  language: 'Language', duration: 'Target duration (seconds)', topic: 'Topic or full script', script_source: 'Script source',
  src_manual: 'Use my text as the script', src_template: 'Offline template draft', src_ollama: 'Generate with Ollama (local AI)',
  build_storyboard: 'Build storyboard', storyboard: 'Storyboard', scenes: 'Scenes', add_scene: 'Add scene',
  narration: 'Narration', overlay: 'On-screen title', visual: 'Visual', motion: 'Motion', transition: 'Transition',
  seconds: 'sec', template: 'Template', choose_media: 'Choose media', remove: 'Remove', move_up: 'Move up', move_down: 'Move down',
  voice: 'Voice', voice_edge: 'Online voice (Edge TTS, internet)', voice_upload: 'My narration audio', voice_none: 'No voice',
  voice_name: 'Voice name', speed: 'Speed', preview_voice: 'Preview voice', music: 'Background music', volume: 'Volume',
  ducking: 'Lower music while speaking', fade_in: 'Fade in (s)', fade_out: 'Fade out (s)', none: 'None',
  captions: 'Captions', captions_on: 'Burn captions into video', style: 'Style', position: 'Position', font_size: 'Font size (0 = auto)',
  color: 'Text colour', outline: 'Outline/box colour', highlight: 'Highlight colour', aspect: 'Aspect ratio',
  render_preview: 'Render preview (720p)', render_final: 'Render final (1080p)', rendering: 'Rendering…',
  images: 'Images', upload: 'Upload', uploading: 'Uploading', drop_here: 'Drop files here or click to choose',
  license: 'License', source: 'Source', no_media: 'No media yet. Upload images, videos or audio you own or are licensed to use.',
  no_projects: 'No projects yet. Create your first reel!', status: 'Status', progress: 'Progress', created: 'Created',
  queued: 'Queued', running: 'Rendering', done: 'Done', failed: 'Failed', cancelled: 'Cancelled',
  select_all: 'Select all', selected: 'selected', filter_all: 'All', outputs: 'Outputs', details: 'Details',
  video: 'Video', analyze: 'Find highlights', analyzing: 'Analyzing…', transcribe: 'Transcribe speech (local Whisper, if installed)',
  use_llm: 'Rank with Ollama (if available)', clip_length: 'Clip length', candidates: 'Highlight candidates', score: 'Score',
  add_clip: 'Add clip', clips: 'Clips to render', start_t: 'Start', end_t: 'End', set_from_player: 'Set from player',
  crop: 'Framing', crop_center: 'Center crop', crop_fit: 'Fit with blurred background', crop_track: 'Follow faces (local OpenCV)',
  manual_split: 'Or split the whole video into equal parts', split_every: 'Split every (s)', transcript: 'Transcript (editable, used for captions)',
  brand_kit: 'Brand kit', primary: 'Primary colour', accent: 'Accent colour', watermark: 'Watermark text', logo: 'Logo image',
  wm_position: 'Watermark/logo position', saved: 'Saved', batch_title: 'Batch generation', batch_help: 'One topic or script per line. Each line becomes its own reel using the settings below.',
  batch_go: 'Queue batch', calendar: 'Content calendar', schedule: 'Planned date', notes: 'Notes', export_csv: 'Export CSV',
  system: 'System status', health: 'Health', providers: 'Providers', ok: 'OK', unavailable: 'Unavailable',
  recent: 'Recent projects', quick_start: 'Quick start', active_jobs: 'Active jobs', stats_done: 'Finished reels',
  disclaimer_media: 'Use only media you own or are licensed to use. License info is stored with each file.',
  not_ai_template: 'Templates are designed backgrounds, not AI-generated images.',
  approx_captions: 'Caption timing follows voice sentence timing when available; otherwise it is approximate.',
  heuristic: 'Scores are heuristic estimates, not predictions of views or virality.',
  confirm_delete: 'Delete this permanently? Output files will be removed.', title: 'Title', edit_cues: 'Edit caption cues',
  cue_help: 'Optional: timed captions for this scene (seconds from scene start). Leave empty for automatic captions.',
  import_srt: 'Import SRT/VTT', add_cue: 'Add cue', total: 'Total', ui_lang: 'ភាសាខ្មែរ', error: 'Error',
  empty_storyboard: 'Build a storyboard first.', loading: 'Loading…', play: 'Play', from: 'from', export_preset: 'Export preset',
  quality: 'Quality', preview_q: 'Preview 720p', final_q: 'Final 1080p', job: 'Job', message: 'Message',
  pull_model: 'To enable AI scripts: docker compose exec ollama ollama pull',
};

const km = {
  ...en,
  app: 'TUFU AI Reel Studio', tagline: 'បង្កើតវីដេអូខ្លីដោយ AI នៅលើម៉ាស៊ីនផ្ទាល់ · ខ្មែរ / English',
  nav_dashboard: 'ផ្ទាំងគ្រប់គ្រង', nav_create: 'បង្កើត', nav_projects: 'គម្រោង', nav_media: 'បណ្ណាល័យមេឌៀ',
  nav_batch: 'បង្កើតច្រើន', nav_calendar: 'ប្រតិទិន', nav_system: 'ប្រព័ន្ធ', nav_brand: 'ម៉ាកយីហោ',
  mode_text: 'អត្ថបទទៅជាវីដេអូ', mode_text_d: 'សរសេរ ឬបង្កើតស្គ្រីប ហើយប្រើរូបភាពរបស់អ្នក ឬគំរូផ្ទៃខាងក្រោយ។',
  mode_image: 'រូបភាពទៅជាវីដេអូ', mode_image_d: 'ធ្វើឱ្យរូបថតមានចលនា ជាមួយការផ្លាស់ប្តូរ សំឡេង និងចំណងជើងរង។',
  mode_long: 'វីដេអូវែងទៅជាវីដេអូខ្លី', mode_long_d: 'ស្វែងរកឈុតល្អៗក្នុងវីដេអូវែង ហើយកាត់ជាទម្រង់បញ្ឈរ។',
  start: 'ចាប់ផ្តើម', next: 'បន្ទាប់', back: 'ថយក្រោយ', cancel: 'បោះបង់', retry: 'ព្យាយាមម្តងទៀត', delete: 'លុប', save: 'រក្សាទុក',
  close: 'បិទ', download: 'ទាញយក', download_zip: 'ទាញយក ZIP', duplicate: 'បង្កើតម្តងទៀត', open_editor: 'បើកក្នុងកម្មវិធីកែ',
  language: 'ភាសា', duration: 'រយៈពេល (វិនាទី)', topic: 'ប្រធានបទ ឬស្គ្រីបពេញ', script_source: 'ប្រភពស្គ្រីប',
  src_manual: 'ប្រើអត្ថបទរបស់ខ្ញុំជាស្គ្រីប', src_template: 'សេចក្តីព្រាងគំរូ (គ្មានអ៊ីនធឺណិត)', src_ollama: 'បង្កើតដោយ Ollama (AI ក្នុងម៉ាស៊ីន)',
  build_storyboard: 'បង្កើតសាច់រឿង', storyboard: 'សាច់រឿង', scenes: 'ឈុត', add_scene: 'បន្ថែមឈុត',
  narration: 'ការនិទាន', overlay: 'ចំណងជើងលើអេក្រង់', visual: 'រូបភាព', motion: 'ចលនា', transition: 'ការផ្លាស់ប្តូរ',
  seconds: 'វិ', template: 'គំរូ', choose_media: 'ជ្រើសមេឌៀ', remove: 'ដកចេញ', move_up: 'ឡើងលើ', move_down: 'ចុះក្រោម',
  voice: 'សំឡេង', voice_edge: 'សំឡេងអនឡាញ (Edge TTS ត្រូវការអ៊ីនធឺណិត)', voice_upload: 'សំឡេងនិទានរបស់ខ្ញុំ', voice_none: 'គ្មានសំឡេង',
  voice_name: 'ឈ្មោះសំឡេង', speed: 'ល្បឿន', preview_voice: 'ស្តាប់សាកល្បង', music: 'តន្ត្រីផ្ទៃខាងក្រោយ', volume: 'កម្រិតសំឡេង',
  ducking: 'បន្ថយតន្ត្រីពេលនិយាយ', fade_in: 'ចូលបន្តិចម្តងៗ (វិ)', fade_out: 'ចេញបន្តិចម្តងៗ (វិ)', none: 'គ្មាន',
  captions: 'ចំណងជើងរង', captions_on: 'ដាក់ចំណងជើងរងក្នុងវីដេអូ', style: 'រចនាប័ទ្ម', position: 'ទីតាំង', font_size: 'ទំហំអក្សរ (0 = ស្វ័យប្រវត្តិ)',
  color: 'ពណ៌អក្សរ', outline: 'ពណ៌គែម/ប្រអប់', highlight: 'ពណ៌រំលេច', aspect: 'សមាមាត្រ',
  render_preview: 'បង្ហាញសាកល្បង (720p)', render_final: 'បង្កើតចុងក្រោយ (1080p)', rendering: 'កំពុងបង្កើត…',
  images: 'រូបភាព', upload: 'ផ្ទុកឡើង', uploading: 'កំពុងផ្ទុកឡើង', drop_here: 'ទម្លាក់ឯកសារនៅទីនេះ ឬចុចដើម្បីជ្រើសរើស',
  license: 'អាជ្ញាប័ណ្ណ', source: 'ប្រភព', no_media: 'មិនទាន់មានមេឌៀ។ ផ្ទុកឡើងរូបភាព វីដេអូ ឬសំឡេងដែលអ្នកជាម្ចាស់ ឬមានសិទ្ធិប្រើ។',
  no_projects: 'មិនទាន់មានគម្រោង។ បង្កើតវីដេអូដំបូងរបស់អ្នក!', status: 'ស្ថានភាព', progress: 'វឌ្ឍនភាព', created: 'បានបង្កើត',
  queued: 'កំពុងរង់ចាំ', running: 'កំពុងបង្កើត', done: 'រួចរាល់', failed: 'បរាជ័យ', cancelled: 'បានបោះបង់',
  select_all: 'ជ្រើសទាំងអស់', selected: 'បានជ្រើស', filter_all: 'ទាំងអស់', outputs: 'លទ្ធផល', details: 'ព័ត៌មានលម្អិត',
  video: 'វីដេអូ', analyze: 'ស្វែងរកឈុតល្អៗ', analyzing: 'កំពុងវិភាគ…', transcribe: 'បំលែងសំដីជាអត្ថបទ (Whisper ក្នុងម៉ាស៊ីន បើមាន)',
  use_llm: 'ចាត់ថ្នាក់ដោយ Ollama (បើមាន)', clip_length: 'ប្រវែងឃ្លីប', candidates: 'ឈុតដែលបានស្នើ', score: 'ពិន្ទុ',
  add_clip: 'បន្ថែមឃ្លីប', clips: 'ឃ្លីបដែលត្រូវបង្កើត', start_t: 'ចាប់ផ្តើម', end_t: 'បញ្ចប់', set_from_player: 'យកពីកម្មវិធីចាក់',
  crop: 'ការកាត់ស៊ុម', crop_center: 'កាត់កណ្តាល', crop_fit: 'ដាក់ពេញ មានផ្ទៃព្រិល', crop_track: 'តាមដានមុខ (OpenCV)',
  manual_split: 'ឬបំបែកវីដេអូទាំងមូលជាផ្នែកស្មើៗគ្នា', split_every: 'បំបែករៀងរាល់ (វិ)', transcript: 'អត្ថបទសំដី (អាចកែបាន សម្រាប់ចំណងជើងរង)',
  brand_kit: 'ម៉ាកយីហោ', primary: 'ពណ៌ចម្បង', accent: 'ពណ៌បន្ទាប់បន្សំ', watermark: 'អក្សរសញ្ញាទឹក', logo: 'រូបឡូហ្គោ',
  wm_position: 'ទីតាំងឡូហ្គោ', saved: 'បានរក្សាទុក', batch_title: 'បង្កើតវីដេអូច្រើនក្នុងពេលតែមួយ', batch_help: 'មួយបន្ទាត់ = មួយប្រធានបទ ឬស្គ្រីប។ បន្ទាត់នីមួយៗក្លាយជាវីដេអូមួយ។',
  batch_go: 'ដាក់ក្នុងជួរ', calendar: 'ប្រតិទិនមាតិកា', schedule: 'កាលបរិច្ឆេទគ្រោង', notes: 'កំណត់ចំណាំ', export_csv: 'នាំចេញ CSV',
  system: 'ស្ថានភាពប្រព័ន្ធ', health: 'សុខភាព', providers: 'សេវាកម្ម', ok: 'ដំណើរការ', unavailable: 'មិនមាន',
  recent: 'គម្រោងថ្មីៗ', quick_start: 'ចាប់ផ្តើមរហ័ស', active_jobs: 'កំពុងដំណើរការ', stats_done: 'វីដេអូរួចរាល់',
  disclaimer_media: 'ប្រើតែមេឌៀដែលអ្នកជាម្ចាស់ ឬមានអាជ្ញាប័ណ្ណ។ ព័ត៌មានអាជ្ញាប័ណ្ណត្រូវបានរក្សាទុកជាមួយឯកសារ។',
  not_ai_template: 'គំរូជាផ្ទៃខាងក្រោយដែលបានរចនា មិនមែនរូបភាពបង្កើតដោយ AI ទេ។',
  approx_captions: 'ពេលវេលាចំណងជើងរងតាមប្រយោគរបស់សំឡេងនៅពេលមាន ផ្សេងពីនេះគឺប្រហាក់ប្រហែល។',
  heuristic: 'ពិន្ទុគឺជាការប៉ាន់ស្មាន មិនមែនការទស្សន៍ទាយចំនួនអ្នកមើលទេ។',
  confirm_delete: 'លុបជាអចិន្ត្រៃយ៍? ឯកសារលទ្ធផលនឹងត្រូវលុប។', title: 'ចំណងជើង', edit_cues: 'កែចំណងជើងរង',
  cue_help: 'ជម្រើស៖ ចំណងជើងរងតាមពេលវេលាសម្រាប់ឈុតនេះ (វិនាទីពីការចាប់ផ្តើមឈុត)។ ទុកទទេសម្រាប់ស្វ័យប្រវត្តិ។',
  import_srt: 'នាំចូល SRT/VTT', add_cue: 'បន្ថែម', total: 'សរុប', ui_lang: 'English', error: 'កំហុស',
  empty_storyboard: 'សូមបង្កើតសាច់រឿងជាមុនសិន។', loading: 'កំពុងផ្ទុក…', play: 'ចាក់', from: 'ពី', export_preset: 'ទម្រង់នាំចេញ',
  quality: 'គុណភាព', preview_q: 'សាកល្បង 720p', final_q: 'ចុងក្រោយ 1080p', job: 'ការងារ', message: 'សារ',
  pull_model: 'ដើម្បីប្រើ AI សរសេរស្គ្រីប៖ docker compose exec ollama ollama pull',
};

const DICTS = { en, km };
const I18nContext = createContext({ t: (k) => k, lang: 'en', setLang: () => {} });

export function I18nProvider({ children }) {
  const [lang, setLangState] = useState(() => loadLocal('tufu.uiLang', 'en'));
  const value = useMemo(() => ({
    lang,
    setLang: (l) => { setLangState(l); saveLocal('tufu.uiLang', l); document.documentElement.lang = l === 'km' ? 'km' : 'en'; },
    t: (key) => (DICTS[lang] && DICTS[lang][key]) || en[key] || key,
  }), [lang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export const useI18n = () => useContext(I18nContext);
export const KEYS = Object.keys(en);
export const DICTIONARIES = DICTS;
