import pdfplumber

import re
pattern = r'^\d{1,2}\s*[А-Яа-яЁёA-Za-z]$'


def get_table(filename: str):
    file = pdfplumber.open(filename)

    page = file.pages[0]

    table = page.extract_table()


    return table


table = get_table('mon.pdf')


def by_ind(ind: int):
    lessons = []
    counter = 0
    for i in table:
        if re.match(pattern, str(i[ind]).strip()):
            counter += 1
            if counter == 2:
                break
        if counter == 1:
            if i[ind] == None:
                #print('i ind none')
                print(f'урок на 2 класса:{i[ind-1]}')
                lessons.append(i[ind-1])
            
            elif i[ind]:
                print(i[ind])
                lessons.append(i[ind])
                
    print(lessons)

def by_name(name: str):
    y = 0
    x = 0
    for i in table:
        # print(f'проход по строке {i}')
        if (name in i) or (name.replace(' ', '') in i):
            for k in i:
                if (name in k) or (name.replace(' ', '') in k) == True:
                    break
                x += 1
            break
        y+= 1
    print(f'x = {x}')
    print(f'y = {y}')

    lessons = []
    for lesson in table[y+1:]:
        #print(lesson[x], type(lesson[x]))
        if re.match(pattern, str(lesson[x]).strip()):
            break
        if lesson[x] == None and lesson[x-1] != None:
            lessons.append(str(lesson[x-1].strip()))
        lessons.append(str(lesson[x]).strip())

    #print(lessons)
    for l in lessons:
        print(l)


    #КООРДИНАТЫ ЯЧЕЙКИ КЛАССА 

    #print(table[y][x])

    # for i in table[y:]:
    #     print(i[x])


by_name(str(input()))