import type { AuthCredentials, AuthErrorCode } from './types';

export function validateAuthCredentials(credentials: AuthCredentials): AuthErrorCode | null {
  if (!credentials || typeof credentials.email !== 'string'
    || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(credentials.email.trim())) {
    return 'authInvalidEmail';
  }
  if (typeof credentials.password !== 'string'
    || Array.from(credentials.password).length < 8
    || Array.from(credentials.password).length > 128) {
    return 'authInvalidPassword';
  }
  return null;
}
