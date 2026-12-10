import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { DbConfigService } from './core/services/db-config.service';
import { TallyConfigService } from './core/services/tally-config.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.html',
})
export class App {
  readonly dbConfigService = inject(DbConfigService);
  readonly tallyConfigService = inject(TallyConfigService);

  constructor() {
    this.dbConfigService.ensureLoaded().subscribe({ error: () => {} });
    this.tallyConfigService.ensureLoaded().subscribe({ error: () => {} });
  }
}
