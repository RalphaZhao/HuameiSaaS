import { describe, expect, it } from 'vitest'
import { passwordCategoryCount, passwordPolicyMessage, passwordValid } from '../access'

describe('password policy', () => {
  it.each([
    ['过短', 'Abcdefgh12!', false],
    ['超过 128 位', 'Aa1!' + 'x'.repeat(125), false],
    ['仅大小写两类', 'Abcdefghijkl', false],
    ['正好 12 位、大小写和数字三类', 'Abcdefghij12', true],
    ['三类但只包含大小写和符号', 'Abcdefghij!!', true],
    ['四类全部包含', 'Abcdefghij1!', true],
    ['正好 128 位', 'Aa1!' + 'x'.repeat(124), true],
  ])('%s', (_name, password, expected) => {
    expect(passwordValid(password)).toBe(expected)
  })

  it('字符类别按大写、小写、数字、符号计数，至少三类即可', () => {
    expect(passwordCategoryCount('Abcdefghij12')).toBe(3)
    expect(passwordCategoryCount('Abcdefghij!!')).toBe(3)
    expect(passwordCategoryCount('Abcdefghij1!')).toBe(4)
    expect(passwordPolicyMessage).toBe('密码需为12至128个字符，且包含大小写字母、数字、符号中的至少三类')
  })
})