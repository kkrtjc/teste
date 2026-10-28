import type { Breed, Bird, Couple } from './AppContext';
import type { BirdMovement } from './sales/types';

export type ValidatedBackup = {
  breeds?: Breed[];
  birds?: Bird[];
  couples?: Couple[];
  movements?: BirdMovement[];
  settings?: any;
};

export type BackupValidationResult =
  | { success: true; data: ValidatedBackup }
  | { success: false; error: string };

/**
 * Validação rigorosa do payload de backup JSON antes de qualquer operação de restauração.
 * Impede injeção de estruturas corrompidas ou tipos inconsistentes.
 */
export function validateBackupPayload(raw: unknown): BackupValidationResult {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { success: false, error: 'Arquivo corrompido: o backup deve ser um objeto JSON válido.' };
  }

  const obj = raw as Record<string, any>;

  const hasAnyKey = Boolean(
    obj.breeds || obj.birds || obj.couples || obj.movements || obj.settings
  );

  if (!hasAnyKey) {
    return {
      success: false,
      error: 'Formato inválido: nenhum módulo reconhecido encontrado no backup (breeds, birds, couples, movements ou settings).'
    };
  }

  const validated: ValidatedBackup = {};

  if (obj.breeds !== undefined) {
    if (!Array.isArray(obj.breeds)) {
      return { success: false, error: 'Formato inválido no campo "breeds": esperado um array.' };
    }
    for (let i = 0; i < obj.breeds.length; i++) {
      const b = obj.breeds[i];
      if (!b || typeof b !== 'object' || !b.id || typeof b.nome !== 'string') {
        return { success: false, error: `Registro de raça inválido na posição ${i}: id e nome são obrigatórios.` };
      }
    }
    validated.breeds = obj.breeds;
  }

  if (obj.birds !== undefined) {
    if (!Array.isArray(obj.birds)) {
      return { success: false, error: 'Formato inválido no campo "birds": esperado um array.' };
    }
    for (let i = 0; i < obj.birds.length; i++) {
      const b = obj.birds[i];
      if (!b || typeof b !== 'object' || !b.id || typeof b.anilha !== 'string') {
        return { success: false, error: `Registro de ave inválido na posição ${i}: id e anilha são obrigatórios.` };
      }
    }
    validated.birds = obj.birds;
  }

  if (obj.couples !== undefined) {
    if (!Array.isArray(obj.couples)) {
      return { success: false, error: 'Formato inválido no campo "couples": esperado um array.' };
    }
    for (let i = 0; i < obj.couples.length; i++) {
      const c = obj.couples[i];
      if (!c || typeof c !== 'object' || !c.id) {
        return { success: false, error: `Registro de casal inválido na posição ${i}: id é obrigatório.` };
      }
    }
    validated.couples = obj.couples;
  }

  if (obj.movements !== undefined) {
    if (!Array.isArray(obj.movements)) {
      return { success: false, error: 'Formato inválido no campo "movements": esperado um array.' };
    }
    for (let i = 0; i < obj.movements.length; i++) {
      const m = obj.movements[i];
      if (!m || typeof m !== 'object' || !m.id || !m.tipo) {
        return { success: false, error: `Registro de movimentação inválido na posição ${i}: id e tipo são obrigatórios.` };
      }
    }
    validated.movements = obj.movements;
  }

  if (obj.settings !== undefined) {
    if (!obj.settings || typeof obj.settings !== 'object' || Array.isArray(obj.settings)) {
      return { success: false, error: 'Formato inválido no campo "settings": esperado um objeto de configurações.' };
    }
    validated.settings = obj.settings;
  }

  return { success: true, data: validated };
}
