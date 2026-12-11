import React from 'react';
import ReactDOM from 'react-dom/client';
import { getUiLanguage, t } from '@/lib/i18n';
import SavedPages from './App';
import '../popup/style.css';
import './style.css';

document.documentElement.lang = getUiLanguage();
document.documentElement.classList.add('saved-options');
document.title = `${t('savedPagesTitle')} · ConstantaE`;

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><SavedPages/></React.StrictMode>);
