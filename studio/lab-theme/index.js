import { IThemeManager } from '@jupyterlab/apputils';

export default {
  id: 'finthesis-lab-theme:plugin',
  autoStart: true,
  requires: [IThemeManager],
  activate: (_, manager) => manager.register({
    name: 'FinThesis Research',
    isLight: false,
    themeScrollbars: true,
    load: () => manager.loadCSS('finthesis-lab-theme/index.css'),
    unload: () => Promise.resolve(),
  }),
};
