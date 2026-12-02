/**
 * Gera app/static/js/vendor/lucide.min.js somente com os ícones usados no sistema
 * (o pacote completo tem ~500 KB). Mantém a mesma API: window.lucide.createIcons(...).
 * Se usar um ícone novo em template/JS, acrescente-o aqui e rode:  npm run build
 */
import {
  createIcons,
  AlertCircle, AlertTriangle, ArrowLeft, Brain, Building, Calendar, CheckCircle, CheckCircle2,
  ChevronDown, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Clock, Columns2, Copy, Cpu,
  Database, ExternalLink, Eye, EyeOff, FileSearch, FileSpreadsheet, FileText, Files, GitCommit, Inbox,
  Info, Key, KeyRound, List, Loader2, Lock, LogIn, LogOut, Menu, MessageCircleQuestion, MessageSquare,
  Package, Pencil, Plus, RefreshCw, RotateCcw, RotateCw, Save, Search, Send, ShieldCheck, Sparkles,
  Sprout, Tag, Tags, TextSearch, Timer, Trash2, Upload, User, UserCheck, Users, Wallet, X, XCircle,
} from 'lucide';

const icons = {
  AlertCircle, AlertTriangle, ArrowLeft, Brain, Building, Calendar, CheckCircle, CheckCircle2,
  ChevronDown, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Clock, Columns2, Copy, Cpu,
  Database, ExternalLink, Eye, EyeOff, FileSearch, FileSpreadsheet, FileText, Files, GitCommit, Inbox,
  Info, Key, KeyRound, List, Loader2, Lock, LogIn, LogOut, Menu, MessageCircleQuestion, MessageSquare,
  Package, Pencil, Plus, RefreshCw, RotateCcw, RotateCw, Save, Search, Send, ShieldCheck, Sparkles,
  Sprout, Tag, Tags, TextSearch, Timer, Trash2, Upload, User, UserCheck, Users, Wallet, X, XCircle,
};

window.lucide = {
  icons,
  createIcons: (opcoes = {}) => createIcons({ icons, ...opcoes }),
};
