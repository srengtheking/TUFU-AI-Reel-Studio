import { lazy } from "react";

const page = (load, name = "default") =>
  lazy(() => load().then((m) => ({ default: m[name] })));
const manage = () => import("./pages/Manage.jsx");
const publisher = () => import("./pages/Publisher.jsx");
const master = () => import("./pages/Master.jsx");
const assistant = () => import("./pages/Assistant.jsx");
const aivideo = () => import("./pages/AIVideo.jsx");
const growth = () => import("./pages/Growth.jsx");

const Dashboard = page(() => import("./pages/Dashboard.jsx"));
const Permissions = page(() => import("./pages/Permissions.jsx"));
const Projects = page(() => import("./pages/Projects.jsx"), "Projects");
const MediaLibrary = page(manage, "MediaLibrary");
const BrandKit = page(manage, "BrandKit");
const Batch = page(manage, "Batch");
const RenderDates = page(manage, "Calendar");
const SystemStatus = page(manage, "SystemStatus");
const ReelStudio = page(() => import("./pages/ReelStudio.jsx"));
const CreateStory = page(() => import("./pages/CreateStory.jsx"));
const CreateLong = page(() => import("./pages/CreateLong.jsx"));
const AIVideo = page(aivideo);
const AIProviders = page(aivideo, "AIProviders");
const AIImage = page(() => import("./pages/AIImage.jsx"));
const Movie = page(() => import("./pages/Movie.jsx"));
const MovieStudio = page(() => import("./pages/MovieStudio.jsx"));
const RealVideo = page(() => import("./pages/RealVideo.jsx"));
const Director = page(() => import("./pages/Director.jsx"));
const Translator = page(() => import("./pages/Translator.jsx"));
const Anime = page(() => import("./pages/Anime.jsx"));
const Episodes = page(() => import("./pages/Episodes.jsx"));
const VoiceManager = page(() => import("./pages/VoiceManager.jsx"));
const Language = page(() => import("./pages/Language.jsx"));
const ScriptWriter = page(() => import("./pages/ScriptWriter.jsx"));
const Research = page(() => import("./pages/Research.jsx"));
const Trends = page(() => import("./pages/Trends.jsx"));
const Planner = page(() => import("./pages/Planner.jsx"));
const Poster = page(() => import("./pages/Poster.jsx"));
const Voices = page(() => import("./pages/Voices.jsx"));
const VideoEditor = page(() => import("./pages/VideoEditor.jsx"));
const SoundStudio = page(() => import("./pages/SoundStudio.jsx"));
const Assistant = page(assistant);
const Comments = page(() => import("./pages/Comments.jsx"));
const OrganicBoost = page(growth, "OrganicBoost");
const PaidPromotion = page(growth, "PaidPromotion");
const MasterAgent = page(master);
const BusinessReports = page(master, "BusinessReports");
const PayoutCenter = page(master, "PayoutCenter");
const Backups = page(master, "Backups");
const Money = page(() => import("./pages/Money.jsx"));
const ProductionAutopilot = page(
  () => import("./pages/ProductionAutopilot.jsx"),
);
const ApprovalCenter = page(() => import("./pages/ApprovalCenter.jsx"));
const TelegramBot = page(() => import("./pages/Telegram.jsx"));
const AutoPublisher = page(publisher, "AutoPublisher");
const PublishForm = page(publisher, "PublishForm");
const PublishHistory = page(publisher, "PublishHistory");
const Analytics = page(publisher, "Analytics");
const Settings = page(publisher, "Settings");
const SocialAccounts = page(publisher, "SocialAccounts");
const ContentCalendar = page(() => import("./pages/Schedule.jsx"));
const Models = page(() => import("./pages/Models.jsx"));
const JobQueue = page(() => import("./pages/JobQueue.jsx"));
const Monitor = page(() => import("./pages/Monitor.jsx"));
const Production = page(() => import("./pages/Production.jsx"));
const Hardware = page(() => import("./pages/Hardware.jsx"));

/** First part of the address -> page. ``key`` restarts a page when its sub-address changes. */
export const PAGES = {
  dashboard: () => <Dashboard />,
  projects: ({ sub }) => <Projects id={sub} key={sub || "list"} />,
  production: () => <Production />,
  media: () => <MediaLibrary />,
  brand: () => <BrandKit />,
  create: ({ sub }) =>
    sub === "text" || sub === "image" ? (
      <CreateStory key={sub} mode={sub} />
    ) : sub === "long" ? (
      <CreateLong />
    ) : (
      <ReelStudio />
    ),
  t2v: () => <AIVideo key="text" mode="text" />,
  i2v: () => <AIVideo key="image" mode="image" />,
  batch: () => <Batch />,
  movies: ({ sub }) => <MovieStudio key={sub || "list"} id={sub} />,
  movie: () => <Movie />,
  realvideo: () => <RealVideo />,
  director: () => <Director />,
  translator: () => <Translator />,
  anime: () => <Anime />,
  episodes: () => <Episodes />,
  voicecast: ({ sub }) => <VoiceManager key={sub || "list"} id={sub} />,
  language: ({ sub }) => <Language tab={sub} key={sub || "review"} />,
  script: () => <ScriptWriter />,
  research: () => <Research />,
  trends: () => <Trends />,
  planner: () => <Planner />,
  poster: () => <Poster />,
  aiimage: () => <AIImage />,
  voices: () => <Voices />,
  editor: ({ query }) => (
    <VideoEditor
      key={query.get("new") || "draft"}
      fresh={query.get("new") === "1"}
    />
  ),
  sound: ({ sub }) => <SoundStudio id={sub} />,
  assistant: ({ sub }) => <Assistant tab={sub} />,
  comments: () => <Comments />,
  organic: () => <OrganicBoost />,
  paid: () => <PaidPromotion />,
  master: ({ sub }) => <MasterAgent tab={sub} key={sub || "control"} />,
  reports: () => <BusinessReports />,
  money: () => <Money />,
  payouts: () => <PayoutCenter />,
  autopilot: () => <ProductionAutopilot />,
  approvals: ({ sub }) => <ApprovalCenter id={sub} />,
  telegram: () => <TelegramBot />,
  publisher: ({ sub, rest }) =>
    sub === "new" ? (
      <PublishForm key={rest[0]} videoJobId={rest[0]} />
    ) : (
      <AutoPublisher />
    ),
  history: () => <PublishHistory />,
  analytics: () => <Analytics />,
  calendar: ({ sub }) =>
    sub === "jobs" ? <RenderDates /> : <ContentCalendar />,
  models: () => <Models />,
  providers: () => <AIProviders />,
  accounts: () => <SocialAccounts />,
  jobs: () => <JobQueue />,
  monitor: () => <Monitor />,
  hardware: () => <Hardware />,
  system: () => <SystemStatus />,
  settings: () => <Settings />,
  permissions: () => <Permissions />,
  backup: () => <Backups />,
};
